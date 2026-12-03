"""Run the eval suite against an agent and save every trial.

Examples:
    # Full baseline of the v1 loop, 5 trials per case
    python -m scripts.evals.run_eval --agent v1 --label baseline

    # Two cases, 1 trial each, to check a new case before a full run
    python -m scripts.evals.run_eval --only flight_search_jfk_sea_constraints,lounge_lookup_amex_jfk --k 1 --label scratch

    # Continue a run that stopped on rate limits (infra failures are re-run)
    python -m scripts.evals.run_eval --label baseline --resume --delay 4

Needs GOOGLE_API_KEY. Set LANGSMITH_TRACING=true and LANGSMITH_API_KEY to
group every trial into one LangSmith trace.
"""

import argparse
import json
import os
from functools import partial
from pathlib import Path

from dotenv import load_dotenv

from scripts.evals.harness import AGENTS, load_cases, run_eval


PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CASES = PROJECT_ROOT / "data" / "evals" / "cases.json"
RESULTS_DIR = PROJECT_ROOT / "data" / "eval_results"


def parse_args():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--agent", default="v1", choices=sorted(AGENTS))
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--k", type=int, default=5, help="trials per case")
    parser.add_argument("--label", required=True, help="name of this run, e.g. baseline")
    parser.add_argument("--out", type=Path, help="defaults to data/eval_results/<label>.json")
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--level", type=int, help="run only this level")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between trials")
    parser.add_argument("--model", default="gemini-3.5-flash-lite", help="key in model_prices.json")
    parser.add_argument("--max-model-calls", type=int, default=15)
    return parser.parse_args()


def main():
    load_dotenv()
    args = parse_args()

    if not (os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY")):
        raise SystemExit(
            "GOOGLE_API_KEY is not set. Without it every trial would fail "
            "as a crash, which says nothing about the agent."
        )

    cases = load_cases(args.cases)
    if args.only:
        wanted = set(args.only.split(","))
        cases = [case for case in cases if case["id"] in wanted]
        missing = wanted - {case["id"] for case in cases}
        if missing:
            raise SystemExit(f"Unknown case ids: {sorted(missing)}")
    if args.level is not None:
        cases = [case for case in cases if case["level"] == args.level]

    agent_fn = partial(AGENTS[args.agent], max_model_calls=args.max_model_calls)
    output_path = args.out or RESULTS_DIR / f"{args.label}.json"

    print(f"Running {len(cases)} cases x {args.k} trials with agent '{args.agent}'")
    report = run_eval(
        cases=cases,
        agent_fn=agent_fn,
        k=args.k,
        output_path=output_path,
        label=args.label,
        agent_name=args.agent,
        model=args.model,
        resume=args.resume,
        delay_s=args.delay,
    )

    summary = report["summary"]
    print("\nSUMMARY")
    print(json.dumps(
        {key: summary[key] for key in (
            "valid_trials", "infra_errors", "pass@1", f"pass^{args.k}",
            "by_level", "failures", "suggested_labels",
        )},
        indent=2,
    ))
    print(f"\nSaved to {output_path}")
    print("Next: read each failed trial and set its 'failure_label'.")


if __name__ == "__main__":
    main()
