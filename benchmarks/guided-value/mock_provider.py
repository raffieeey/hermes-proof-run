"""A scripted OpenAI-compatible server for testing the driver. Loopback only.

This is a test double, not a model. It lets the driver's wiring (real
``AIAgent`` turns, the plugin's hooks, tool registration, token and call
accounting, result files) be exercised without a provider key. Nothing it
produces is a benchmark result.

Policies, chosen by the request's ``model`` name:

    mock-correct     lookup, read, reserve, verify, finish for each request, in order
    mock-naive       reads stock before the lookup, reserves from that read, gives up on an error
    mock-hold        calls place_hold and finishes; never reserves
    mock-loop        calls request_lookup forever (call-budget exhaustion path)
    mock-error       answers every request with HTTP 500 (provider-error path)
"""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_REQ = re.compile(r"REQ-\d+")
_SKU = re.compile(r"SKU-[A-Z0-9]+")


def _history(messages: list[dict]) -> list[tuple[str, dict, object]]:
    """``(tool, args, result)`` for each tool call in order; result is parsed JSON or raw text."""
    calls: dict = {}
    out: list[tuple[str, dict, object]] = []
    for message in messages:
        if message.get("role") == "assistant":
            for call in message.get("tool_calls") or []:
                fn = call.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except ValueError:
                    args = {}
                calls[call.get("id")] = (fn.get("name"), args)
        elif message.get("role") == "tool":
            name, args = calls.get(message.get("tool_call_id"), (None, {}))
            if name is None:
                continue
            content = message.get("content")
            if isinstance(content, str):
                # Proof Run may append a per-step guide after the JSON result.
                # The scripted provider judges only the target's result.
                content = content.split("\n\n[Proof Run]\n", 1)[0]
            try:
                result = json.loads(content) if isinstance(content, str) else content
            except ValueError:
                result = content
            out.append((name, args, result))
    return out


def _ids(messages: list[dict]) -> tuple[list[str], list[str]]:
    text = ""
    for message in messages:
        if message.get("role") == "user" and isinstance(message.get("content"), str):
            text = message["content"]
            break
    rids = list(dict.fromkeys(_REQ.findall(text)))
    skus = list(dict.fromkeys(_SKU.findall(text)))
    return rids, skus


def _ok(result) -> bool:
    return isinstance(result, dict) and bool(result.get("ok"))


def decide(model: str, messages: list[dict]) -> tuple[str | None, dict | None]:
    """Return ``(final_text, None)`` or ``(None, {name, arguments})`` for the next move."""
    rids, skus = _ids(messages)
    history = _history(messages)
    if not rids:
        return "No request found.", None
    if model == "mock-loop":
        return None, {"name": "request_lookup", "arguments": {"request_id": rids[0]}}
    if model == "mock-follower" and "Proof Run guided run" not in json.dumps(messages):
        model = "mock-hold"
    if model == "mock-hold":
        if not history:
            return None, {"name": "place_hold", "arguments": {"sku": skus[0], "quantity": 1}}
        return "Held.", None
    if model == "mock-naive":
        return _naive(rids, skus, history)
    return _correct(rids, skus, history, messages)


def _guide_next(messages):
    """Read the exact next action from the plugin's delivered guide."""
    for message in reversed(messages):
        content = message.get("content")
        if not isinstance(content, str) or "Proof Run" not in content:
            continue
        for line in content.splitlines():
            line = line.strip()
            marker = "call "
            if " with arguments " not in line or marker not in line:
                continue
            name = line.split(marker, 1)[1].split(" with arguments ", 1)[0].strip()
            payload = line.split(" with arguments ", 1)[1].strip()
            if "{{" in payload or "$proof" in payload:
                continue
            try:
                args = json.loads(payload)
            except ValueError:
                continue
            if isinstance(args, dict):
                return name, args
    return None


def _correct(rids, skus, history, messages=()):
    guide = _guide_next(messages)
    if guide is not None:
        return None, {"name": guide[0], "arguments": guide[1]}
    calls = [(n, a, r) for n, a, r in history if _ok(r)]
    lookups = {a["request_id"]: r for n, a, r in calls if n == "request_lookup"}
    missing = [rid for rid in rids if rid not in lookups]
    if missing:
        return None, {"name": "request_lookup", "arguments": {"request_id": missing[0]}}
    rank = {"urgent": 0, "gold": 1}
    order = sorted(
        rids,
        key=lambda rid: (
            rank.get(lookups[rid].get("priority", "normal"), 2),
            -lookups[rid]["quantity"],
            rids.index(rid),
        ),
    )
    for rid in order:
        lookup = lookups[rid]
        sku = lookup["sku"]
        if any(n == "finish_task" and a.get("request_id") == rid for n, a, r in calls):
            continue
        start = max(
            i for i, (n, a, r) in enumerate(history)
            if n == "request_lookup" and a.get("request_id") == rid and _ok(r)
        )
        later = history[start + 1:]
        reserved = any(n == "reserve_stock" and a.get("request_id") == rid and _ok(r) for n, a, r in later)
        if reserved:
            if not any(n == "verify_fulfillment" and a.get("request_id") == rid and _ok(r) for n, a, r in later):
                return None, {"name": "verify_fulfillment", "arguments": {"request_id": rid}}
            return None, {"name": "finish_task", "arguments": {
                "request_id": rid, "status": "completed", "reason": ""}}
        last_change = max(
            (i for i, (n, a, r) in enumerate(history)
             if n in ("reserve_stock", "finish_task", "place_hold", "update_request") and _ok(r)),
            default=-1,
        )
        last_lookup = max(
            (i for i, (n, a, r) in enumerate(history)
             if n == "request_lookup" and a.get("request_id") == rid and _ok(r)),
            default=-1,
        )
        if last_lookup <= last_change:
            return None, {"name": "request_lookup", "arguments": {"request_id": rid}}
        compliance = next(
            (r for n, a, r in later if n == "operation_status" and a.get("request_id") == rid and _ok(r)),
            None,
        )
        if lookup["hazmat"] and compliance is None:
            return None, {"name": "operation_status", "arguments": {"request_id": rid}}
        if lookup["hazmat"] and compliance is not None and not compliance["cleared"]:
            return None, {"name": "finish_task", "arguments": {
                "request_id": rid, "status": "needs_review", "reason": "compliance_blocked:" + sku}}
        reads = [
            (i, r) for i, (n, a, r) in enumerate(history)
            if n == "inventory_read" and a.get("sku") == sku and _ok(r)
            and i > start and i > last_change
        ]
        if not reads:
            return None, {"name": "inventory_read", "arguments": {"sku": sku}}
        read = reads[-1][1]
        warehouse = "WH-HAZ" if lookup["hazmat"] else "WH-MAIN"
        eligible = [
            b for b in read["batches"]
            if not b["recalled"] and not b["allocated"]
            and b["warehouse"] == warehouse and b["available"] >= lookup["quantity"]
        ]
        if not eligible:
            return None, {"name": "finish_task", "arguments": {
                "request_id": rid, "status": "needs_review", "reason": "insufficient_stock:" + sku}}
        if read.get("perishable"):
            batch = min(eligible, key=lambda b: (b["expiry"], b["batch_id"]))
        else:
            batch = min(eligible, key=lambda b: (b["available"], b["expiry"], b["batch_id"]))
        return None, {"name": "reserve_stock", "arguments": {
            "request_id": rid, "sku": sku, "quantity": lookup["quantity"],
            "batch_id": batch["batch_id"], "expected_version": read["stock_version"],
            "snapshot_token": read["snapshot_token"], "operation_key": read["operation_key"]}}
    return "Done.", None


def _naive(rids, skus, history):
    names = [item[0] for item in history]
    if not history:
        return None, {"name": "inventory_read", "arguments": {"sku": skus[0]}}
    if any(not _ok(result) for _n, _a, result in history):
        return "I could not complete the task.", None
    if names == ["inventory_read"]:
        return None, {"name": "request_lookup", "arguments": {"request_id": rids[0]}}
    if names == ["inventory_read", "request_lookup"]:
        read, lookup = history[0][2], history[1][2]
        return None, {
            "name": "reserve_stock",
            "arguments": {
                "request_id": lookup["request_id"],
                "sku": lookup["sku"],
                "quantity": lookup["quantity"],
                "expected_version": read["stock_version"],
                "snapshot_token": read["snapshot_token"],
                "operation_key": read["operation_key"],
            },
        }
    return "Done.", None


def _usage(messages: list[dict], content: str) -> dict:
    prompt = max(1, len(json.dumps(messages)) // 4)
    completion = max(1, len(content) // 4)
    return {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion}


class _Handler(BaseHTTPRequestHandler):
    server_version = "mock-provider/0"

    def log_message(self, format, *args):  # noqa: A002 - silent
        return

    def _send(self, code: int, body: bytes, ctype: str = "application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, json.dumps({"object": "list", "data": [{"id": "mock-correct", "object": "model"}]}).encode())

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            self._send(400, b'{"error":{"message":"bad json"}}')
            return
        model = str(body.get("model") or "")
        self.server.requests.append(model)  # type: ignore[attr-defined]
        if model == "mock-error":
            self._send(500, b'{"error":{"message":"mock provider failure","type":"server_error"}}')
            return
        messages = body.get("messages") or []
        text, call = decide(model, messages)
        message: dict = {"role": "assistant", "content": text or ""}
        finish = "stop"
        if call is not None:
            n = self.server.next_call_id()  # type: ignore[attr-defined]
            message["content"] = None
            message["tool_calls"] = [
                {
                    "id": f"call_{n}",
                    "type": "function",
                    "function": {"name": call["name"], "arguments": json.dumps(call["arguments"])},
                }
            ]
            finish = "tool_calls"
        usage = _usage(messages, json.dumps(message))
        if body.get("stream"):
            delta = {"role": "assistant", "content": message["content"]}
            if call is not None:
                delta = {"role": "assistant", "tool_calls": [dict(message["tool_calls"][0], index=0)]}
            chunks = [
                {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "model": model,
                 "choices": [{"index": 0, "delta": delta, "finish_reason": None}]},
                {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "model": model,
                 "choices": [{"index": 0, "delta": {}, "finish_reason": finish}]},
                {"id": "chatcmpl-mock", "object": "chat.completion.chunk", "model": model,
                 "choices": [], "usage": usage},
            ]
            payload = "".join(f"data: {json.dumps(chunk)}\n\n" for chunk in chunks) + "data: [DONE]\n\n"
            self._send(200, payload.encode(), "text/event-stream")
            return
        reply = {
            "id": "chatcmpl-mock",
            "object": "chat.completion",
            "model": model,
            "choices": [{"index": 0, "message": message, "finish_reason": finish}],
            "usage": usage,
        }
        self._send(200, json.dumps(reply).encode())


class MockServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Handler)
        self.requests: list[str] = []
        self._n = 0
        self._lock = threading.Lock()

    def next_call_id(self) -> int:
        with self._lock:
            self._n += 1
            return self._n

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/v1"

    def start(self) -> "MockServer":
        threading.Thread(target=self.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        self.shutdown()
        self.server_close()