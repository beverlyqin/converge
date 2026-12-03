"""Print eval runs side by side as a markdown table.

    python -m scripts.evals.compare_runs data/eval_results/baseline.json data/eval_results/v2.json

Summaries are recomputed from the trials, so hand-added failure labels are counted.
"""

import json
import sys
from pathlib import Path

from scripts.evals.metrics import summarize


def fmt(value, kind=""):
    if value is None:
        return "–"
    return {"%": f"{value:.0%}", "$": f"${value:.6f}", "s": f"{value:.1f}s"}.get(kind, f"{value:.1f}")


def main(paths):
    reports = [json.loads(Path(p).read_text()) for p in paths]
    k = reports[0]["k"]
    summaries = [summarize(r["trials"], k) for r in reports]

    rows = [
        ("pass@1", "pass@1", "%"),
        (f"pass^{k}", f"pass^{k}", "%"),
        ("Latency median", "latency_median_s", "s"),
        ("Latency p95", "latency_p95_s", "s"),
        ("Model calls (mean)", "mean_model_calls", ""),
        ("Tool calls (mean)", "mean_tool_calls", ""),
        ("Tokens (mean)", "mean_tokens", ""),
        ("Cost per trial", "mean_cost_usd", "$"),
    ]
    print("| Metric | " + " | ".join(r["label"] for r in reports) + " |")
    print("|---|" + "---:|" * len(reports))
    for name, key, kind in rows:
        print(f"| {name} | " + " | ".join(fmt(s[key], kind) for s in summaries) + " |")
    for level in sorted({lvl for s in summaries for lvl in s["by_level"]}):
        cells = [s["by_level"].get(level, {}) for s in summaries]
        print(f"| Level {level} pass@1 / pass^{k} | "
              + " | ".join(f"{fmt(c.get('pass@1'), '%')} / {fmt(c.get(f'pass^{k}'), '%')}" for c in cells) + " |")
    for label in sorted({lbl for s in summaries for lbl in s["failure_labels"]}):
        print(f"| Failures: {label} | " + " | ".join(str(s["failure_labels"].get(label, 0)) for s in summaries) + " |")


if __name__ == "__main__":
    main(sys.argv[1:])
