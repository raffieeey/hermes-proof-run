"""Small statistics for the A/B results. Stdlib only.

Pass rates use the Wilson score interval. The difference of two independent
proportions uses Newcombe's hybrid score interval (method 10), which behaves at
0% and 100% where the Wald interval does not. ``fisher_two_sided`` is the exact
two-sided p-value for a 2x2 table, by summing hypergeometric probabilities no
larger than the observed one.
"""

from __future__ import annotations

import math
import random
import statistics

Z95 = 1.959963984540054


def wilson(passed: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson score interval for ``passed`` successes in ``n`` trials."""
    if n <= 0:
        return (float("nan"), float("nan"))
    if not 0 <= passed <= n:
        raise ValueError("passed must be between 0 and n")
    p = passed / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def newcombe_diff(passed1: int, n1: int, passed2: int, n2: int, z: float = Z95) -> tuple[float, float, float]:
    """Difference ``p1 - p2`` with Newcombe's hybrid score interval: ``(diff, low, high)``."""
    if n1 <= 0 or n2 <= 0:
        return (float("nan"), float("nan"), float("nan"))
    p1, p2 = passed1 / n1, passed2 / n2
    l1, u1 = wilson(passed1, n1, z)
    l2, u2 = wilson(passed2, n2, z)
    diff = p1 - p2
    low = diff - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2)
    high = diff + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2)
    return (diff, max(-1.0, low), min(1.0, high))


def fisher_two_sided(a: int, b: int, c: int, d: int) -> float:
    """Exact two-sided p for the table [[a, b], [c, d]] (rows are arms, columns pass/fail)."""
    row1, row2, col1 = a + b, c + d, a + c
    total = row1 + row2
    if total == 0:
        return float("nan")

    def prob(x: int) -> float:
        return math.comb(row1, x) * math.comb(row2, col1 - x) / math.comb(total, col1)

    observed = prob(a)
    low, high = max(0, col1 - row2), min(row1, col1)
    return min(1.0, sum(p for p in (prob(x) for x in range(low, high + 1)) if p <= observed * (1 + 1e-9)))


def describe(values: list[float]) -> dict:
    """Count, mean, median, min, max and sum; empty input gives Nones."""
    if not values:
        return {"n": 0, "mean": None, "median": None, "min": None, "max": None, "sum": None}
    return {
        "n": len(values),
        "mean": round(statistics.fmean(values), 3),
        "median": round(statistics.median(values), 3),
        "min": min(values),
        "max": max(values),
        "sum": round(sum(values), 3),
    }


def _r(x: float) -> float:
    return round(x, 4)


def _p(x: float) -> float:
    """Keep tiny p-values visible instead of rounding them to zero."""
    return float(f"{x:.3g}")


def arm_summary(runs: list[dict]) -> dict:
    """Pass rate with Wilson 95% interval, plus calls, tokens and wall time."""
    n = len(runs)
    passed = sum(1 for run in runs if run["passed"])
    low, high = wilson(passed, n)
    provider_errors = sum(1 for run in runs if run.get("provider_error"))
    return {
        "runs": n,
        "passed": passed,
        "pass_rate": _r(passed / n) if n else None,
        "wilson95": [_r(low), _r(high)] if n else None,
        "provider_error_runs": provider_errors,
        "api_calls": describe([run["api_calls"] for run in runs if run.get("api_calls") is not None]),
        "total_tokens": describe([run["total_tokens"] for run in runs if run.get("total_tokens") is not None]),
        "wall_s": describe([run["wall_s"] for run in runs if run.get("wall_s") is not None]),
        "target_rejections": describe([run["target_rejections"] for run in runs if run.get("target_rejections") is not None]),
    }


def compare(guided: list[dict], unguided: list[dict]) -> dict:
    """Guided minus unguided pass rate with Newcombe 95% interval and Fisher's exact p."""
    g_pass = sum(1 for run in guided if run["passed"])
    u_pass = sum(1 for run in unguided if run["passed"])
    g_n, u_n = len(guided), len(unguided)
    if not g_n or not u_n:
        return {"difference": None}
    diff, low, high = newcombe_diff(g_pass, g_n, u_pass, u_n)
    return {
        "difference": _r(diff),
        "newcombe95": [_r(low), _r(high)],
        "fisher_exact_p": _p(fisher_two_sided(g_pass, g_n - g_pass, u_pass, u_n - u_pass)),
    }


def paired_analysis(guided: list[dict], unguided: list[dict], *, iters: int = 10000, seed: int = 7) -> dict:
    """Matched-pair and task-cluster analysis for a clustered A/B design.

    Runs at the same ``(task, k)`` share an instance; runs of one template share
    a taught procedure. The independent-proportion interval is descriptive only.
    The McNemar exact test uses the matched pairs; the bootstrap resamples whole
    task templates and is the interval to quote for a new-task claim.
    """
    a = {(r["task"], r.get("k")): bool(r["passed"]) for r in guided}
    b = {(r["task"], r.get("k")): bool(r["passed"]) for r in unguided}
    keys = sorted(set(a) & set(b))
    both = only_a = only_b = neither = 0
    for key in keys:
        pa, pb = a[key], b[key]
        both += pa and pb
        only_a += pa and not pb
        only_b += pb and not pa
        neither += not pa and not pb
    n_discordant = only_a + only_b
    if n_discordant == 0:
        p_value = 1.0
    else:
        k = min(only_a, only_b)
        p_value = min(1.0, 2 * sum(math.comb(n_discordant, i) for i in range(k + 1)) / (2 ** n_discordant))
    by_task: dict[str, dict[str, int]] = {}
    for task in sorted({r["task"] for r in guided} | {r["task"] for r in unguided}):
        gr = [r for r in guided if r["task"] == task]
        ur = [r for r in unguided if r["task"] == task]
        by_task[task] = {
            "guided_passed": sum(1 for r in gr if r["passed"]),
            "guided_runs": len(gr),
            "unguided_passed": sum(1 for r in ur if r["passed"]),
            "unguided_runs": len(ur),
        }
    tasks = sorted(by_task)
    rng = random.Random(seed)
    diffs = []
    if tasks:
        for _ in range(iters):
            sample = [rng.choice(tasks) for _ in tasks]
            gp = gn = up = un = 0
            for task in sample:
                gp += by_task[task]["guided_passed"]
                gn += by_task[task]["guided_runs"]
                up += by_task[task]["unguided_passed"]
                un += by_task[task]["unguided_runs"]
            if gn and un:
                diffs.append(gp / gn - up / un)
    diffs.sort()
    cluster = None
    if diffs:
        cluster = {
            "low": round(diffs[int(0.025 * len(diffs))], 4),
            "high": round(diffs[int(0.975 * len(diffs)) - 1], 4),
            "mean": round(statistics.fmean(diffs), 4),
            "iterations": iters,
        }
    return {
        "matched_pairs": len(keys),
        "both_passed": both,
        "only_guided": only_a,
        "only_unguided": only_b,
        "neither_passed": neither,
        "mcnemar_exact_p": _p(p_value),
        "task_cluster_bootstrap": cluster,
        "by_task": by_task,
        "note": (
            "mcnemar_exact_p and task_cluster_bootstrap are the paired/clustered "
            "analysis; the pooled Newcombe/Fisher values are descriptive only."
        ),
    }


def reading(guided: list[dict], unguided: list[dict]) -> str:
    """A neutral one-line reading of the comparison. Never says 'superior'."""
    if not guided or not unguided:
        return "no comparison: an arm has no runs"
    g_pass = sum(1 for run in guided if run["passed"])
    u_pass = sum(1 for run in unguided if run["passed"])
    if g_pass == len(guided) and u_pass == len(unguided):
        return "ceiling: both arms passed every run, so this task set does not discriminate the arms"
    if g_pass == 0 and u_pass == 0:
        return "floor: neither arm passed a run, so this task set does not discriminate the arms"
    diff, low, high = newcombe_diff(g_pass, len(guided), u_pass, len(unguided))
    if low <= 0 <= high:
        direction = "higher" if diff > 0 else ("lower" if diff < 0 else "equal")
        return f"no detectable difference: the guided pass rate is {direction} but the 95% interval for the difference includes 0"
    if diff > 0:
        return "guided pass rate higher, 95% interval for the difference excludes 0; applies to this task set only"
    return "guided pass rate lower, 95% interval for the difference excludes 0"