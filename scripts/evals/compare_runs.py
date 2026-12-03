"""Compare eval runs side by side as a markdown table.

Recomputes each summary from the saved trials, so failure labels you add by
hand after a run are counted.

Example:
    python -m scripts.evals.compare_runs data/eval_results/baseline.json data/eval_results/v2.json
"""

import argparse
import json
from pathlib import Path

from scripts.evals.metrics import summarize


def fmt(value, kind: str = "num") -> str:
    if value is None:
        return "–"
    if kind == "pct":
        return f"{value:.0%}"
    if kind == "usd":
        return f"${value:.6f}"
    if kind == "sec":
        return f"{value:.1f}s"
    if isinstance(value, float):
        return f"{value:.1f}"
    return str(value)


def load(path: Path) -> tuple[str, dict]:
    report = json.loads(path.read_text(encoding="utf-8"))
    return report["label"], summarize(report["trials"], report["k"])


def build_table(runs: list[tuple[str, dict]]) -> str:
    k = runs[0][1]["k"]
    labels = [label for label, _ in runs]
    summaries = [summary for _, summary in runs]

    rows = [
        ("Valid trials", lambda s: fmt(s["valid_trials"])),
        ("Infra errors (excluded)", lambda s: fmt(s["infra_errors"])),
        ("pass@1", lambda s: fmt(s["pass@1"], "pct")),
        (f"pass^{k}", lambda s: fmt(s[f"pass^{k}"], "pct")),
    ]

    levels = sorted({level for s in summaries for level in s["by_level"]})
    for level in levels:
        rows.append((
            f"Level {level} pass@1 / pass^{k}",
            lambda s, level=level: (
                f"{fmt(s['by_level'].get(level, {}).get('pass@1'), 'pct')} / "
                f"{fmt(s['by_level'].get(level, {}).get(f'pass^{k}'), 'pct')}"
            ),
        ))

    rows += [
        ("Latency median / p95", lambda s: f"{fmt(s['latency_s']['median'], 'sec')} / {fmt(s['latency_s']['p95'], 'sec')}"),
        ("Model calls (mean)", lambda s: fmt(s["model_calls"]["mean"])),
        ("Tool calls (mean)", lambda s: fmt(s["tool_calls"]["mean"])),
        ("Input tokens (mean)", lambda s: fmt(s["input_tokens"]["mean"])),
        ("Output tokens (mean)", lambda s: fmt(s["output_tokens"]["mean"])),
        ("Cost per trial", lambda s: fmt(s["cost_usd_per_trial"], "usd")),
    ]

    lines = [
        "| Metric | " + " | ".join(labels) + " |",
        "|---|" + "---:|" * len(labels),
    ]
    for name, getter in rows:
        lines.append(f"| {name} | " + " | ".join(getter(s) for s in summaries) + " |")

    all_labels = sorted({
        label
        for s in summaries
        for label in s["failure_labels"]
    })
    if all_labels:
        lines += ["", "| Failure label | " + " | ".join(labels) + " |",
                  "|---|" + "---:|" * len(labels)]
        for failure in all_labels:
            lines.append(
                f"| {failure} | "
                + " | ".join(str(s["failure_labels"].get(failure, 0)) for s in summaries)
                + " |"
            )

    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Compare eval result files.")
    parser.add_argument("results", nargs="+", type=Path)
    args = parser.parse_args()

    runs = [load(path) for path in args.results]
    if len({summary["k"] for _, summary in runs}) > 1:
        raise SystemExit("All runs must use the same k to compare pass^k.")

    print(build_table(runs))


if __name__ == "__main__":
    main()
