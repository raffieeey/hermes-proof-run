"""Live-result bindings for guided procedures.

A read result value can be substituted into a later action without guessing it.
The substitution is stored as structure, and a run resolves it only from a
successful matching read in that run.
"""
from __future__ import annotations

import copy
import json
import re
import time

from .core import READ_ONLY_TOOLS, fact_key

_DYNAMIC = "live_result"
_SELECT = "select"
MIN_STRING = 4
# A read is fresh for the same window the gate documents for remembered reads.
MAX_READ_AGE = 300.0
_SELECT_OPS = {"==", "!=", "in", ">", ">=", "<", "<="}
_SELECT_DIRS = {"asc", "desc"}
_SELECT_REQUIRE = {"first", "unique"}
_SELECT_KEYS = {"$proof", "tool", "args", "from", "where", "order_by", "field", "require"}
_SELECT_FIELD = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}")
_VOLATILE = re.compile(
    r"(?:token|version|revision|(?:^|_)id$|(?:^|_)key$|nonce|cursor|etag|checksum|digest|hash|sequence|serial)",
    re.IGNORECASE,
)


class BindingError(ValueError):
    """A recorded value cannot be bound to exactly one live read field."""


def _walk(value, path=()):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(item, path + (key,))
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from _walk(item, path + (index,))
    else:
        yield list(path), value


def _candidates(step: dict) -> list[dict]:
    """Scalar read-result values recorded before this action, latest read wins.

    Candidates stay separate per (tool, field): two fields can legitimately hold
    the same value in one demonstration (a request quantity and an available
    count), and collapsing them by value silently binds the wrong field.
    """
    seen: dict[tuple, dict] = {}
    order = 0
    for predicate in step.get("preconditions") or []:
        if predicate.get("tool") not in READ_ONLY_TOOLS or predicate.get("op") == "sha256==":
            continue
        for suffix, value in _walk(predicate.get("value")):
            if type(value) not in (str, int, float, bool):
                continue
            if isinstance(value, str) and len(value) < MIN_STRING and not suffix:
                continue
            path = [predicate["field"], *suffix]
            key = (
                predicate["tool"],
                json.dumps(predicate.get("args_match") or {}, sort_keys=True, default=str),
                tuple(path), type(value).__name__, repr(value),
            )
            order += 1
            seen[key] = {
                "tool": predicate["tool"],
                "args": copy.deepcopy(predicate.get("args_match") or {}),
                "field": predicate["field"],
                **({"path": path} if suffix else {}),
                "recorded": copy.deepcopy(value),
                "order": order,
            }
    return list(seen.values())


def _slot(candidate: dict) -> dict:
    return {
        "$proof": _DYNAMIC,
        "tool": candidate["tool"],
        "args": copy.deepcopy(candidate["args"]),
        "field": candidate["field"],
        **({"path": copy.deepcopy(candidate["path"])} if "path" in candidate else {}),
    }


def _leaf_field(candidate):
    path = candidate.get("path") or []
    return path[-1] if path and isinstance(path[-1], str) else candidate.get("field")


def _eligible(candidate: dict, key: str | None) -> bool:
    field = _leaf_field(candidate)
    return key == field or bool(_VOLATILE.search(str(field or "")))


def _unique(candidates: list[dict]) -> list[dict]:
    """Identity includes the read arguments: equal values from two reads differ."""
    seen: dict[tuple, dict] = {}
    for candidate in candidates:
        key = (
            candidate["tool"],
            json.dumps(candidate.get("args") or {}, sort_keys=True, default=str),
            candidate["field"],
            tuple(candidate.get("path") or [candidate["field"]]),
            type(candidate["recorded"]).__name__,
            repr(candidate["recorded"]),
        )
        seen[key] = candidate
    return list(seen.values())


def _refuse_duplicate_leaves(candidates):
    groups = {}
    for candidate in candidates:
        if "path" not in candidate:
            continue
        identity = (candidate["tool"], json.dumps(candidate["args"], sort_keys=True), candidate["field"])
        groups.setdefault(identity, set()).add(tuple(candidate["path"]))
    if any(len(paths) > 1 for paths in groups.values()):
        raise BindingError("equal values occur in multiple nested read leaves; review the procedure")


def _prefer_field(candidates: list[dict], key: str | None) -> list[dict]:
    """Rank candidates by how well their field name matches the argument key.

    An exact name wins. Otherwise shared tokens decide: ``expected_version`` is
    served by ``stock_version`` before ``source_revision``.
    """
    if key is None:
        return candidates
    exact = [c for c in candidates if _leaf_field(c) == key]
    if exact:
        return exact
    wanted = set(str(key).lower().split("_"))
    scored = [
        (len(wanted & set(str(_leaf_field(c) or "").lower().split("_"))), c)
        for c in candidates
    ]
    best = max((score for score, _c in scored), default=0)
    if best <= 0:
        return candidates
    return [c for score, c in scored if score == best]


def _disambiguate(candidates: list[dict], siblings) -> list[dict]:
    """Prefer reads whose own arguments agree most with the action's fields.

    Two requests can both record quantity 5. The action carries a request id and
    a SKU, so the lookup agreeing on both is the source; a stock read that
    agrees only on the SKU is not. A tie stays ambiguous and is refused later.
    """
    if not isinstance(siblings, dict) or not siblings:
        return candidates
    scored = []
    for candidate in candidates:
        score = 0
        for key, value in (candidate.get("args") or {}).items():
            if key in siblings and siblings[key] == value:
                # An identifier agrees for a stronger reason than a stable
                # attribute: the request id picks the entity, the SKU only
                # describes it.
                score += 2 if _VOLATILE.search(str(key)) else 1
        scored.append((score, candidate))
    best = max((score for score, _candidate in scored), default=0)
    if best <= 0:
        return candidates
    return [candidate for score, candidate in scored if score == best]


def _bind_value(value, candidates: list[dict], used: list[dict], key: str | None = None, siblings=None):
    if isinstance(value, str):
        strings = [
            c for c in candidates
            if isinstance(c["recorded"], str) and c["recorded"] in value and _eligible(c, key)
            and (len(c["recorded"]) >= MIN_STRING or (value == c["recorded"] and key == _leaf_field(c)))
        ]
        if not strings:
            return value
        # One candidate per recorded value. A field matching the argument key wins;
        # if more than one read still matches, refuse instead of guessing a source.
        grouped: dict[str, list[dict]] = {}
        for candidate in strings:
            grouped.setdefault(candidate["recorded"], []).append(candidate)
        by_value: dict[str, dict] = {}
        for recorded, group in grouped.items():
            _refuse_duplicate_leaves(group)
            # Field-name agreement first: ``expected_version`` belongs to the
            # stock read, not to a request lookup that also returned the value.
            pool = _prefer_field(group, key)
            pool = _disambiguate(pool, siblings)
            unique = _unique(pool)
            if len(unique) > 1:
                fields = ", ".join(
                    sorted({f"{c['tool']}.{c['field']}" for c in unique})
                )
                raise BindingError(
                    f"the value {recorded!r} could come from more than one read "
                    f"({fields}); record distinct values or review the procedure"
                )
            by_value[recorded] = unique[0]
        chosen = sorted(by_value.values(), key=lambda c: len(c["recorded"]), reverse=True)
        chosen.sort(key=lambda c: value.find(c["recorded"]))
        parts: list = []
        position = 0
        for candidate in chosen:
            start = value.find(candidate["recorded"], position)
            if start < 0:
                continue
            if start > position:
                parts.append(value[position:start])
            parts.append(_slot(candidate))
            used.append(candidate)
            position = start + len(candidate["recorded"])
        if not parts:
            return value
        if position < len(value):
            parts.append(value[position:])
        return {"$proof": "concat", "parts": parts}
    if isinstance(value, list):
        return [_bind_value(item, candidates, used, key, siblings) for item in value]
    if isinstance(value, dict):
        return {
            item_key: _bind_value(item, candidates, used, item_key, value)
            for item_key, item in value.items()
        }
    if isinstance(value, bool):
        matches = [
            c for c in candidates
            if type(c["recorded"]) is bool and c["recorded"] is value and _eligible(c, key)
        ]
        return _bind_scalar(value, matches, used, key, siblings)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        matches = [
            c for c in candidates
            if type(c["recorded"]) in (int, float)
            and not isinstance(c["recorded"], bool)
            and c["recorded"] == value
            and _eligible(c, key)
        ]
        return _bind_scalar(value, matches, used, key, siblings)
    return value


def _bind_scalar(value, matches: list[dict], used: list[dict], key: str | None, siblings=None):
    """Bind one scalar to exactly one read field, or refuse an ambiguous map."""
    if not matches:
        return value
    _refuse_duplicate_leaves(matches)
    unique = _unique(_disambiguate(_prefer_field(matches, key), siblings))
    if len(unique) == 1:
        used.append(unique[0])
        return _slot(unique[0])
    fields = ", ".join(sorted({f"{c['tool']}.{c['field']}" for c in unique}))
    raise BindingError(
        f"the value {value!r} could come from more than one read field ({fields}); "
        "record distinct values or review the procedure"
    )



def bind_step(step: dict) -> tuple[dict, list[dict]]:
    """Return an action-args template with live slots, plus the bindings used."""
    used: list[dict] = []
    template = _bind_value(copy.deepcopy(step.get("args") or {}), _candidates(step), used)
    unique = []
    seen = set()
    for candidate in used:
        key = (candidate["tool"], json.dumps(candidate["args"], sort_keys=True),
               tuple(candidate.get("path") or [candidate["field"]]), repr(candidate["recorded"]))
        if key in seen:
            continue
        seen.add(key)
        unique.append(candidate)
    return template, unique


def valid_path(marker):
    path = marker.get("path", [marker.get("field")])
    return (isinstance(path, list) and bool(path) and path[0] == marker.get("field")
            and all(isinstance(part, str) or (type(part) is int and part >= 0) for part in path))


def marker_name(marker):
    text = str(marker.get("tool"))
    for part in marker.get("path") or [marker.get("field")]:
        text += f"[{part}]" if type(part) is int else f".{part}"
    return text


def valid_selector(marker) -> bool:
    if not isinstance(marker, dict) or set(marker) - _SELECT_KEYS:
        return False
    if marker.get("$proof") != _SELECT:
        return False
    if not isinstance(marker.get("tool"), str) or not marker["tool"]:
        return False
    if not isinstance(marker.get("args"), dict):
        return False
    if not isinstance(marker.get("from"), str) or not _SELECT_FIELD.fullmatch(marker["from"]):
        return False
    if not isinstance(marker.get("field"), str) or not _SELECT_FIELD.fullmatch(marker["field"]):
        return False
    if marker.get("require", "first") not in _SELECT_REQUIRE:
        return False
    where = marker.get("where", [])
    if not isinstance(where, list) or len(where) > 16:
        return False
    for item in where:
        if not isinstance(item, dict) or set(item) != {"field", "op", "value"}:
            return False
        if not isinstance(item.get("field"), str) or not _SELECT_FIELD.fullmatch(item["field"]):
            return False
        if item.get("op") not in _SELECT_OPS:
            return False
        if item["op"] == "in" and not isinstance(item.get("value"), list):
            return False
    order_by = marker.get("order_by", [])
    if not isinstance(order_by, list) or len(order_by) > 4:
        return False
    for item in order_by:
        if not isinstance(item, dict) or set(item) != {"field", "dir"}:
            return False
        if not isinstance(item.get("field"), str) or not _SELECT_FIELD.fullmatch(item["field"]):
            return False
        if item.get("dir") not in _SELECT_DIRS:
            return False
    return True


def selector_name(marker: dict) -> str:
    return f"{marker.get('tool')}.{marker.get('from')}.{marker.get('field')}"


def _select_value(item: dict, field: str):
    value = item.get(field)
    if type(value) not in (str, int, float, bool):
        raise BindingError(f"selector field {field!r} is not a scalar")
    return value


def _select_match(item: dict, condition: dict, reads: dict):
    value = item.get(condition["field"])
    right = condition.get("value")
    if isinstance(right, dict) and right.get("$proof"):
        right, missing = resolve_dynamic(right, reads)
        if missing:
            return None, "a selector condition value is not ready"
    op = condition["op"]
    try:
        if op == "==":
            ok = value == right
        elif op == "!=":
            ok = value != right
        elif op == "in":
            ok = value in right
        elif op in (">", ">=", "<", "<="):
            if type(value) not in (int, float, str) or type(right) not in (int, float, str):
                return None, "selector comparison is not numeric or string"
            ok = {
                ">": value > right,
                ">=": value >= right,
                "<": value < right,
                "<=": value <= right,
            }[op]
        else:
            return None, "selector operator is invalid"
    except (TypeError, ValueError):
        return None, "selector comparison failed"
    return ok, ""


def _resolve_selector(marker: dict, reads: dict):
    if not valid_selector(marker):
        return None, False, "the selector is invalid"
    args, missing = resolve_dynamic(marker.get("args") or {}, reads)
    if missing:
        return None, False, "the selector's read arguments are not ready"
    tool = marker["tool"]
    try:
        key = fact_key(tool, args)
    except Exception:
        return None, False, "the selector has invalid read arguments"
    read = reads.get(key)
    if not isinstance(read, dict):
        return None, False, f"no successful {tool} read with arguments {args!r}"
    observed = read.get("observed_at")
    if not isinstance(observed, (int, float)) or time.monotonic() - observed > MAX_READ_AGE:
        return None, False, f"the {tool} read is older than {MAX_READ_AGE:g} seconds"
    result = read.get("result")
    items = result.get(marker["from"]) if isinstance(result, dict) else None
    if not isinstance(items, list) or not items:
        return None, False, f"the selector source {selector_name(marker)} is missing"
    selected = []
    for item in items:
        if not isinstance(item, dict):
            return None, False, "the selector source contains a non-object item"
        matched = True
        for condition in marker.get("where", []):
            ok, reason = _select_match(item, condition, reads)
            if ok is None:
                return None, False, reason
            if not ok:
                matched = False
                break
        if matched:
            selected.append(item)
    if not selected:
        return None, False, "no item matches the selector"
    if marker.get("require", "first") == "unique" and len(selected) != 1:
        return None, False, "the selector is ambiguous"
    order_by = marker.get("order_by", [])
    for order in reversed(order_by):
        field = order["field"]
        values = [_select_value(item, field) for item in selected]
        if len({type(value) for value in values}) != 1:
            return None, False, "selector order values have mixed types"
        try:
            selected.sort(key=lambda item: _select_value(item, field), reverse=order["dir"] == "desc")
        except TypeError:
            return None, False, "selector order comparison failed"
    value = selected[0].get(marker["field"])
    if type(value) not in (str, int, float, bool):
        return None, False, f"the selected field {selector_name(marker)} is not a scalar"
    return copy.deepcopy(value), True, ""


def _lookup_marker(marker: dict, reads: dict):
    if marker.get("$proof") == _SELECT:
        return _resolve_selector(marker, reads)
    tool, args, field = marker.get("tool"), marker.get("args"), marker.get("field")
    if not isinstance(tool, str) or not isinstance(args, dict) or not isinstance(field, str):
        return None, False, "the live slot is invalid"
    try:
        key = fact_key(tool, args)
    except Exception:
        return None, False, "the live slot has invalid read arguments"
    read = reads.get(key)
    if not isinstance(read, dict):
        return None, False, f"no successful {tool} read with arguments {args!r}"
    observed = read.get("observed_at")
    if not isinstance(observed, (int, float)) or time.monotonic() - observed > MAX_READ_AGE:
        return None, False, f"the {tool} read is older than {MAX_READ_AGE:g} seconds"
    value = read.get("result")
    if not valid_path(marker):
        return None, False, "the live slot path is invalid"
    for part in marker.get("path", [field]):
        if isinstance(value, dict) and isinstance(part, str) and part in value:
            value = value[part]
        elif isinstance(value, list) and type(part) is int and 0 <= part < len(value):
            value = value[part]
        else:
            return None, False, f"the live field {marker_name(marker)} is missing"
    if type(value) not in (str, int, float, bool):
        return None, False, f"the live field {marker_name(marker)} is not a scalar"
    return copy.deepcopy(value), True, ""


def resolve_dynamic(value, reads: dict):
    """Resolve live slots from this run's reads; returns (value, missing list)."""
    missing: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            marker = node.get("$proof")
            if marker == _DYNAMIC:
                resolved, ok, _reason = _lookup_marker(node, reads)
                if not ok:
                    missing.append(marker_name(node))
                    return node
                return resolved
            if marker == _SELECT:
                resolved, ok, _reason = _resolve_selector(node, reads)
                if not ok:
                    missing.append(selector_name(node))
                    return node
                return resolved
            if marker == "concat":
                out = []
                for part in node.get("parts") or []:
                    resolved = walk(part)
                    if isinstance(resolved, dict) and resolved.get("$proof"):
                        out.append(str(resolved))
                    else:
                        out.append(resolved if isinstance(resolved, str) else str(resolved))
                return "".join(out)
            return {key: walk(item) for key, item in node.items()}
        if isinstance(node, list):
            return [walk(item) for item in node]
        return node

    return walk(value), missing


def marker_reads(template, inputs: dict | None = None) -> list[dict]:
    """The read calls a template's live slots depend on, de-duplicated."""
    found: list[dict] = []
    seen = set()

    def walk(node):
        if isinstance(node, dict):
            if node.get("$proof") == _DYNAMIC and isinstance(node.get("tool"), str):
                key = (node.get("tool"), repr(node.get("args")), repr(node.get("path") or [node.get("field")]))
                if key not in seen:
                    seen.add(key)
                    found.append({
                        "tool": node["tool"],
                        "args": copy.deepcopy(node.get("args") or {}),
                        "field": node.get("field"),
                        **({"path": copy.deepcopy(node["path"])} if "path" in node else {}),
                    })
                return
            if node.get("$proof") == _SELECT and isinstance(node.get("tool"), str):
                key = (node.get("tool"), repr(node.get("args")), "select", node.get("from"))
                if key not in seen:
                    seen.add(key)
                    found.append({
                        "tool": node["tool"],
                        "args": copy.deepcopy(node.get("args") or {}),
                        "field": node.get("from"),
                    })
                return
            for item in node.values():
                walk(item)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(template)
    return found
