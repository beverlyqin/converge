"""Aggregate metrics over eval trials.

A *trial* is one run of the agent on one case. Each case runs k times.

- pass@1: share of all valid trials that passed. "How often does a single
  run succeed?"
- pass^k: share of cases whose first k valid trials ALL passed. "Can I
  trust it to succeed every time?" pass^k can never exceed pass@1.

Trials that failed for infrastructure reasons (rate limits, provider
outages) say nothing about the agent, so they are excluded from both
metrics and reported separately.
"""

from collections import Counter, defaultdict
from statistics import mean, median


def valid_trials(trials: list[dict]) -> list[dict]:
    return [
        trial
        for trial in trials
        if trial.get("error_type") != "infra"
    ]


def pass_at_1(trials: list[dict]) -> float | None:
    valid = valid_trials(trials)

    if not valid:
        return None

    return sum(trial["passed"] for trial in valid) / len(valid)


def pass_hat_k(trials: list[dict], k: int) -> tuple[float | None, int]:
    """Return (pass^k, number of cases that had at least k valid trials)."""

    by_case = defaultdict(list)

    for trial in sorted(valid_trials(trials), key=lambda t: t["trial"]):
        by_case[trial["case_id"]].append(trial)

    eligible = [
        case_trials[:k]
        for case_trials in by_case.values()
        if len(case_trials) >= k
    ]

    if not eligible:
        return None, 0

    all_passed = sum(
        all(trial["passed"] for trial in case_trials)
        for case_trials in eligible
    )

    return all_passed / len(eligible), len(eligible)


def percentile(values: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile; fine for small eval sets."""

    if not values:
        return None

    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, round(fraction * len(ordered)) - 1))

    return ordered[index]


def describe(values: list[float]) -> dict:
    if not values:
        return {"mean": None, "median": None, "p95": None}

    return {
        "mean": mean(values),
        "median": median(values),
        "p95": percentile(values, 0.95),
    }


def summarize(trials: list[dict], k: int) -> dict:
    valid = valid_trials(trials)
    pass_k, cases_with_k = pass_hat_k(trials, k)

    by_level = {}
    for level in sorted({trial["level"] for trial in trials}):
        level_trials = [t for t in trials if t["level"] == level]
        level_pass_k, level_cases = pass_hat_k(level_trials, k)
        by_level[str(level)] = {
            "pass@1": pass_at_1(level_trials),
            f"pass^{k}": level_pass_k,
            "cases": level_cases,
        }

    costs = [t["cost_usd"] for t in valid if t.get("cost_usd") is not None]

    failed = [t for t in valid if not t["passed"]]

    return {
        "k": k,
        "trials": len(trials),
        "valid_trials": len(valid),
        "infra_errors": len(trials) - len(valid),
        "pass@1": pass_at_1(trials),
        f"pass^{k}": pass_k,
        f"cases_with_{k}_trials": cases_with_k,
        "by_level": by_level,
        "latency_s": describe([t["latency_s"] for t in valid]),
        "model_calls": describe([t["model_calls"] for t in valid]),
        "tool_calls": describe([t["tool_calls"] for t in valid]),
        "input_tokens": describe([t["input_tokens"] for t in valid]),
        "output_tokens": describe([t["output_tokens"] for t in valid]),
        "cost_usd_total": sum(costs) if costs else None,
        "cost_usd_per_trial": mean(costs) if costs else None,
        "failures": len(failed),
        "failure_labels": dict(
            Counter(t.get("failure_label") or "unlabeled" for t in failed)
        ),
        "suggested_labels": dict(
            Counter(t.get("suggested_label") or "none" for t in failed)
        ),
    }
