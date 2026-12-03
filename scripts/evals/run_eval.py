"""Run the eval cases against an agent.

    python -m scripts.evals.run_eval --label baseline --delay 4
    python -m scripts.evals.run_eval --label scratch --k 1 --only case_a,case_b
    python -m scripts.evals.run_eval --label baseline --resume   # re-run rate-limited trials
"""

import argparse
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from scripts.evals.harness import AGENTS, load_cases, run_eval


ROOT = Path(__file__).resolve().parents[2]


def main():
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--agent", default="v1", choices=sorted(AGENTS))
    parser.add_argument("--k", type=int, default=5)
    parser.add_argument("--only", help="comma-separated case ids")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between trials")
    args = parser.parse_args()

    if not os.getenv("GOOGLE_API_KEY"):
        raise SystemExit("GOOGLE_API_KEY is not set; every trial would crash.")

    cases = load_cases(ROOT / "data" / "evals" / "cases.json")
    if args.only:
        cases = [c for c in cases if c["id"] in args.only.split(",")]

    output = ROOT / "data" / "eval_results" / f"{args.label}.json"
    report = run_eval(cases, AGENTS[args.agent], args.k, output, args.label, args.resume, args.delay)

    print(json.dumps(report["summary"], indent=2))
    print(f"Saved to {output}. Next: set failure_label on every failed trial.")


if __name__ == "__main__":
    main()
