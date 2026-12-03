"""Eval harness: run an agent on each case k times, check and record every trial.

The harness only needs an agent function (question -> AgentRun), so the same
cases score the v1 loop now and the LangGraph agent later.
Case format: data/evals/README.md
"""

import json
import time
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from langsmith import traceable

from scripts.evals.evaluate_agent_live import arguments_match
from scripts.evals.metrics import summarize


PRICES_PATH = Path(__file__).resolve().parents[2] / "data" / "evals" / "model_prices.json"
MODEL = "gemini-3.5-flash-lite"
MAX_MODEL_CALLS = 15
INFRA_ERROR_MARKERS = ("429", "resource_exhausted", "503", "unavailable", "timed out")


@dataclass
class AgentRun:
    answer: str
    trace: list[dict]  # [{"name": ..., "args": ...}]
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    error: str | None = None
    error_type: str | None = None  # "loop", "crash", or "infra"


class LoopLimitExceeded(RuntimeError):
    pass


class CountingModel:
    """Wraps the chat model to count calls and tokens and stop runaway loops."""

    def __init__(self, model, max_calls: int):
        self.model = model
        self.max_calls = max_calls
        self.calls = self.input_tokens = self.output_tokens = 0

    def invoke(self, messages, *args, **kwargs):
        if self.calls >= self.max_calls:
            raise LoopLimitExceeded(f"more than {self.max_calls} model calls")
        self.calls += 1
        response = self.model.invoke(messages, *args, **kwargs)
        usage = getattr(response, "usage_metadata", None) or {}
        self.input_tokens += usage.get("input_tokens", 0)
        self.output_tokens += usage.get("output_tokens", 0)
        return response


class RecordingTool:
    """Wraps a tool to record each call, so the trace survives a crash."""

    def __init__(self, tool, trace: list[dict]):
        self.tool = tool
        self.trace = trace

    def invoke(self, args):
        self.trace.append({"name": self.tool.name, "args": args})
        return self.tool.invoke(args)


def classify_error(error: Exception) -> str:
    if isinstance(error, LoopLimitExceeded):
        return "loop"
    text = str(error).lower()
    return "infra" if any(m in text for m in INFRA_ERROR_MARKERS) else "crash"


def run_v1_agent(question: str, model=None, tool_map=None, max_model_calls=MAX_MODEL_CALLS) -> AgentRun:
    """Run the original loop in backend/app/agent/meetup_agent.py."""

    from backend.app.agent.meetup_agent import get_model_with_tools, run_tool_loop, tools_by_name

    trace = []
    counting = CountingModel(model or get_model_with_tools(), max_model_calls)
    tools = {name: RecordingTool(tool, trace) for name, tool in (tool_map or tools_by_name).items()}
    run = AgentRun(answer="", trace=trace)
    start = time.perf_counter()

    try:
        run.answer = run_tool_loop(question, counting, tools)
    except Exception as error:  # the harness must survive any agent failure
        run.error = f"{type(error).__name__}: {error}"
        run.error_type = classify_error(error)

    run.latency_s = time.perf_counter() - start
    run.model_calls = counting.calls
    run.input_tokens = counting.input_tokens
    run.output_tokens = counting.output_tokens
    return run


AGENTS = {"v1": run_v1_agent}


@lru_cache(maxsize=1)
def tool_defaults() -> dict[str, dict]:
    """Default arguments per tool. A model may omit them and still be correct."""

    from backend.app.agent.meetup_agent import tools_by_name

    return {
        name: {arg: f.default for arg, f in tool.args_schema.model_fields.items() if not f.is_required()}
        for name, tool in tools_by_name.items()
    }


def _contains(answer: str, needle) -> bool:
    options = needle if isinstance(needle, list) else [needle]
    return any(option.lower() in answer.lower() for option in options)


def check_trial(case: dict, run: AgentRun) -> dict[str, bool]:
    """Return {check_name: passed} for every check the case defines."""

    checks = {"no_error": run.error is None}

    if "expected_tools" in case:
        expected = case["expected_tools"]
        if case.get("tool_match") == "names":
            checks["tools"] = Counter(c["name"] for c in run.trace) == Counter(e["name"] for e in expected)
        else:
            actual = [
                {"name": c["name"], "args": {**tool_defaults().get(c["name"], {}), **c["args"]}}
                for c in run.trace
            ]
            try:
                checks["tools"] = arguments_match(actual, expected)
            except KeyError:
                checks["tools"] = False

    if "answer_must_include" in case:
        checks["answer_must_include"] = all(_contains(run.answer, n) for n in case["answer_must_include"])
    if "answer_must_not_include" in case:
        checks["answer_must_not_include"] = not any(_contains(run.answer, n) for n in case["answer_must_not_include"])
    if case.get("must_ask_question"):
        checks["asks_question"] = "?" in run.answer
    if "max_tool_calls" in case:
        checks["max_tool_calls"] = len(run.trace) <= case["max_tool_calls"]

    return checks


def trial_cost(run: AgentRun, prices: dict) -> float | None:
    price = prices.get(MODEL, {})
    if price.get("input_per_million_usd") is None or price.get("output_per_million_usd") is None:
        return None
    return (run.input_tokens * price["input_per_million_usd"]
            + run.output_tokens * price["output_per_million_usd"]) / 1_000_000


def load_cases(path) -> list[dict]:
    cases = json.loads(Path(path).read_text(encoding="utf-8"))
    duplicates = [i for i, n in Counter(c["id"] for c in cases).items() if n > 1]
    if duplicates:
        raise ValueError(f"Duplicate case ids: {duplicates}")
    return cases


def run_eval(cases, agent_fn, k, output_path, label, resume=False, delay_s=0.0, prices=None, log=print) -> dict:
    """Run every case k times. Saves after each trial so a rate limit loses nothing."""

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if prices is None:
        prices = json.loads(PRICES_PATH.read_text(encoding="utf-8"))

    trials = []
    if resume and output_path.exists():
        # Keep finished trials; re-run the ones that hit infrastructure errors.
        trials = [t for t in json.loads(output_path.read_text())["trials"] if t["error_type"] != "infra"]
    done = {(t["case_id"], t["trial"]) for t in trials}

    # With LANGSMITH_TRACING=true, each trial becomes one trace with the model and tool calls inside.
    traced_agent = traceable(name="eval_trial")(agent_fn)

    def save():
        report = {"label": label, "k": k, "trials": trials, "summary": summarize(trials, k)}
        output_path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
        return report

    for case in cases:
        for trial in range(1, k + 1):
            if (case["id"], trial) in done:
                continue

            run = traced_agent(case["input"], langsmith_extra={"metadata": {"case_id": case["id"], "trial": trial}})
            checks = check_trial(case, run)
            trials.append({
                "case_id": case["id"],
                "level": case["level"],
                "trial": trial,
                "passed": run.error_type != "infra" and all(checks.values()),
                "checks": checks,
                "answer": run.answer,
                "trace": run.trace,
                "error": run.error,
                "error_type": run.error_type,
                "model_calls": run.model_calls,
                "tool_calls": len(run.trace),
                "input_tokens": run.input_tokens,
                "output_tokens": run.output_tokens,
                "latency_s": round(run.latency_s, 3),
                "cost_usd": trial_cost(run, prices),
                "failure_label": None,
                "notes": "",
            })
            t = trials[-1]
            status = "INFRA" if t["error_type"] == "infra" else ("PASS" if t["passed"] else "FAIL")
            log(f"[{status}] {case['id']} {trial}/{k}")
            save()
            time.sleep(delay_s)

    return save()
