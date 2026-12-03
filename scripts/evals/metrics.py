"""Eval metrics.

pass@1: share of trials that passed ("does one try work?").
pass^k: share of cases whose first k trials all passed ("does it work every time?").
Trials that failed on infrastructure (rate limits, outages) say nothing about the
agent, so they are left out of both.
"""

from collections import Counter, defaultdict
from statistics import mean, median


def valid(trials):
    return [t for t in trials if t["error_type"] != "infra"]


def pass_at_1(trials):
    trials = valid(trials)
    return sum(t["passed"] for t in trials) / len(trials) if trials else None


def pass_hat_k(trials, k):
    by_case = defaultdict(list)
    for t in sorted(valid(trials), key=lambda t: t["trial"]):
        by_case[t["case_id"]].append(t["passed"])
    eligible = [results[:k] for results in by_case.values() if len(results) >= k]
    return sum(all(r) for r in eligible) / len(eligible) if eligible else None


def summarize(trials, k):
    ok = valid(trials)
    failed = [t for t in ok if not t["passed"]]
    costs = [t["cost_usd"] for t in ok if t["cost_usd"] is not None]
    latencies = sorted(t["latency_s"] for t in ok)

    return {
        "valid_trials": len(ok),
        "infra_errors": len(trials) - len(ok),
        "pass@1": pass_at_1(trials),
        f"pass^{k}": pass_hat_k(trials, k),
        "by_level": {
            level: {
                "pass@1": pass_at_1([t for t in trials if t["level"] == level]),
                f"pass^{k}": pass_hat_k([t for t in trials if t["level"] == level], k),
            }
            for level in sorted({t["level"] for t in trials})
        },
        "latency_median_s": median(latencies) if latencies else None,
        "latency_p95_s": latencies[int(0.95 * (len(latencies) - 1))] if latencies else None,
        "mean_model_calls": mean(t["model_calls"] for t in ok) if ok else None,
        "mean_tool_calls": mean(t["tool_calls"] for t in ok) if ok else None,
        "mean_tokens": mean(t["input_tokens"] + t["output_tokens"] for t in ok) if ok else None,
        "mean_cost_usd": mean(costs) if costs else None,
        "failure_labels": dict(Counter(t["failure_label"] or "unlabeled" for t in failed)),
    }
