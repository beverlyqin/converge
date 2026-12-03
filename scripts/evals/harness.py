"""Eval harness: run an agent on cases k times, check each trial, record stats.

The harness only needs an *agent function*: question in, AgentRun out.
That keeps it agent-agnostic, so the same cases and checks score the v1
loop now and the LangGraph v2 agent in Step 2.

Case format and check definitions: data/evals/README.md
"""

import json
import os
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from scripts.evals.evaluate_agent_live import arguments_match
from scripts.evals.metrics import summarize


PROJECT_ROOT = Path(__file__).resolve().parents[2]
PRICES_PATH = PROJECT_ROOT / "data" / "evals" / "model_prices.json"

INFRA_ERROR_MARKERS = (
    "429",
    "resource_exhausted",
    "rate limit",
    "503",
    "unavailable",
    "deadline_exceeded",
    "connection",
    "timed out",
)


# ---------------------------------------------------------------------------
# What one agent run produces
# ---------------------------------------------------------------------------

@dataclass
class AgentRun:
    answer: str
    trace: list[dict]  # [{"name": ..., "args": ..., "error": ...}]
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    latency_s: float = 0.0
    error: str | None = None
    error_type: str | None = None  # "loop", "crash", or "infra"
    extra: dict = field(default_factory=dict)


class LoopLimitExceeded(RuntimeError):
    """The agent kept calling the model past the harness safety limit."""


def classify_error(error: BaseException) -> str:
    if isinstance(error, LoopLimitExceeded):
        return "loop"

    text = f"{type(error).__name__}: {error}".lower()

    if any(marker in text for marker in INFRA_ERROR_MARKERS):
        return "infra"

    return "crash"


# ---------------------------------------------------------------------------
# Instrumentation wrappers (no changes to the agent code needed)
# ---------------------------------------------------------------------------

class CountingModel:
    """Wrap a chat model: count calls, sum token usage, stop runaway loops."""

    def __init__(self, model, max_calls: int):
        self.model = model
        self.max_calls = max_calls
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def invoke(self, messages, *args, **kwargs):
        if self.calls >= self.max_calls:
            raise LoopLimitExceeded(
                f"Agent exceeded {self.max_calls} model calls"
            )

        self.calls += 1
        response = self.model.invoke(messages, *args, **kwargs)

        usage = getattr(response, "usage_metadata", None) or {}
        self.input_tokens += usage.get("input_tokens", 0) or 0
        self.output_tokens += usage.get("output_tokens", 0) or 0

        return response


class RecordingTool:
    """Wrap a tool so every call is recorded, even if the run later crashes."""

    def __init__(self, tool, trace: list[dict]):
        self.tool = tool
        self.name = getattr(tool, "name", None)
        self.trace = trace

    def invoke(self, args, *rest, **kwargs):
        entry = {"name": self.name, "args": args, "error": None}
        self.trace.append(entry)

        try:
            return self.tool.invoke(args, *rest, **kwargs)
        except Exception as error:
            entry["error"] = f"{type(error).__name__}: {error}"
            raise


class RecordingToolMap(dict):
    """Tool lookup that also records calls to tools that do not exist."""

    def __init__(self, tools: dict, trace: list[dict]):
        super().__init__(
            {name: RecordingTool(tool, trace) for name, tool in tools.items()}
        )
        self.trace = trace

    def __missing__(self, name):
        self.trace.append(
            {"name": name, "args": None, "error": "unknown tool"}
        )
        raise KeyError(name)


# ---------------------------------------------------------------------------
# Agent adapters
# ---------------------------------------------------------------------------

def run_v1_agent(
    question: str,
    model=None,
    tool_map: dict | None = None,
    max_model_calls: int = 15,
) -> AgentRun:
    """Run the original hand-written loop (backend/app/agent/meetup_agent.py)."""

    from backend.app.agent.meetup_agent import (
        get_model_with_tools,
        run_tool_loop,
        tools_by_name,
    )

    trace: list[dict] = []
    counting_model = CountingModel(
        model or get_model_with_tools(),
        max_calls=max_model_calls,
    )
    recording_tools = RecordingToolMap(tool_map or tools_by_name, trace)

    answer = ""
    error = None
    error_type = None
    start = time.perf_counter()

    try:
        answer, _ = run_tool_loop(
            question=question,
            model_with_tools=counting_model,
            tool_map=recording_tools,
            return_trace=True,
        )
    except Exception as exc:  # the harness must survive any agent failure
        error = f"{type(exc).__name__}: {exc}"
        error_type = classify_error(exc)

    return AgentRun(
        answer=answer or "",
        trace=trace,
        model_calls=counting_model.calls,
        input_tokens=counting_model.input_tokens,
        output_tokens=counting_model.output_tokens,
        latency_s=time.perf_counter() - start,
        error=error,
        error_type=error_type,
    )


AGENTS: dict[str, Callable[..., AgentRun]] = {
    "v1": run_v1_agent,
}


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

def _contains(answer: str, needle) -> bool:
    """A needle is a string, or a list of alternatives (any one may match)."""

    options = needle if isinstance(needle, list) else [needle]
    lowered = answer.lower()

    return any(option.lower() in lowered for option in options)


def tool_defaults() -> dict[str, dict]:
    """Default argument values for each agent tool, from the tool schemas.

    A model may omit an argument that has a default (e.g. max_stops=1).
    That is a correct call, so defaults are filled in before comparing.
    """

    from backend.app.agent.meetup_agent import tools_by_name

    defaults = {}
    for name, tool in tools_by_name.items():
        fields = getattr(tool.args_schema, "model_fields", {})
        defaults[name] = {
            arg: info.default
            for arg, info in fields.items()
            if not info.is_required()
        }
    return defaults


def check_trial(
    case: dict,
    run: AgentRun,
    defaults: dict[str, dict] | None = None,
) -> dict[str, bool]:
    """Return {check_name: passed} for every check the case defines."""

    results: dict[str, bool] = {}
    answer = run.answer or ""
    defaults = defaults or {}

    results["no_error"] = run.error is None

    if "expected_tools" in case:
        expected = case["expected_tools"]
        actual = [
            {
                "name": call["name"],
                "args": {
                    **defaults.get(call["name"], {}),
                    **(call["args"] or {}),
                },
            }
            for call in run.trace
        ]

        if case.get("tool_match", "exact") == "names":
            results["tools"] = (
                Counter(c["name"] for c in actual)
                == Counter(e["name"] for e in expected)
            )
        else:
            try:
                results["tools"] = arguments_match(actual, expected)
            except (KeyError, TypeError):
                results["tools"] = False

    if "answer_must_include" in case:
        results["answer_must_include"] = all(
            _contains(answer, needle)
            for needle in case["answer_must_include"]
        )

    if "answer_must_not_include" in case:
        results["answer_must_not_include"] = not any(
            _contains(answer, needle)
            for needle in case["answer_must_not_include"]
        )

    if case.get("must_ask_question"):
        results["asks_question"] = "?" in answer

    if "max_tool_calls" in case:
        results["max_tool_calls"] = len(run.trace) <= case["max_tool_calls"]

    return results


def suggest_label(case: dict, run: AgentRun, checks: dict[str, bool]) -> str | None:
    """A mechanical first guess. Confirm it by reading the trace."""

    if all(checks.values()):
        return None

    if run.error_type in ("loop", "crash"):
        return "crash_or_loop"

    if checks.get("tools") is False:
        expected_names = Counter(e["name"] for e in case["expected_tools"])
        actual_names = Counter(c["name"] for c in run.trace)

        if not case["expected_tools"] and run.trace:
            return "failed_to_ask"
        if expected_names == actual_names:
            return "bad_arguments"
        return "wrong_tool"

    if checks.get("asks_question") is False:
        return "failed_to_ask"

    if checks.get("answer_must_not_include") is False:
        return "hallucinated_fact"

    if checks.get("answer_must_include") is False:
        return "missing_information"

    if checks.get("max_tool_calls") is False:
        return "over_budget"

    return "other"


# ---------------------------------------------------------------------------
# Running an eval
# ---------------------------------------------------------------------------

def load_cases(path: Path) -> list[dict]:
    cases = json.loads(Path(path).read_text(encoding="utf-8"))

    ids = [case["id"] for case in cases]
    duplicates = [i for i, n in Counter(ids).items() if n > 1]
    if duplicates:
        raise ValueError(f"Duplicate case ids: {duplicates}")

    for case in cases:
        for required in ("id", "level", "category", "input"):
            if required not in case:
                raise ValueError(f"Case {case.get('id')} is missing '{required}'")

    return cases


def load_prices(path: Path = PRICES_PATH) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def trial_cost(run: AgentRun, model: str, prices: dict) -> float | None:
    price = prices.get(model) or {}
    input_price = price.get("input_per_million_usd")
    output_price = price.get("output_per_million_usd")

    if input_price is None or output_price is None:
        return None

    return (
        run.input_tokens * input_price
        + run.output_tokens * output_price
    ) / 1_000_000


def _langsmith_trace(case: dict, trial: int, label: str):
    """Group each trial into one LangSmith trace when tracing is enabled."""

    if os.getenv("LANGSMITH_TRACING", "").lower() not in ("true", "1"):
        return None

    from langsmith import trace

    return trace(
        name=f"eval:{case['id']}",
        run_type="chain",
        inputs={"question": case["input"]},
        tags=[f"eval:{label}", f"level:{case['level']}"],
        metadata={"case_id": case["id"], "trial": trial, "eval_label": label},
    )


def run_trial(
    case: dict,
    trial: int,
    agent_fn: Callable[[str], AgentRun],
    label: str,
    model: str,
    prices: dict,
    defaults: dict[str, dict] | None = None,
) -> dict:
    tracer = _langsmith_trace(case, trial, label)
    trace_id = None

    if tracer is None:
        run = agent_fn(case["input"])
    else:
        with tracer as run_tree:
            run = agent_fn(case["input"])
            run_tree.end(outputs={"answer": run.answer, "error": run.error})
            trace_id = str(run_tree.trace_id)

    checks = check_trial(case, run, defaults)
    passed = run.error_type != "infra" and all(checks.values())

    return {
        "case_id": case["id"],
        "level": case["level"],
        "category": case["category"],
        "trial": trial,
        "passed": passed,
        "checks": checks,
        "answer": run.answer,
        "trace": run.trace,
        "model_calls": run.model_calls,
        "tool_calls": len(run.trace),
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "latency_s": round(run.latency_s, 3),
        "cost_usd": trial_cost(run, model, prices),
        "error": run.error,
        "error_type": run.error_type,
        "langsmith_trace_id": trace_id,
        "suggested_label": suggest_label(case, run, checks),
        "failure_label": None,
        "notes": "",
    }


def run_eval(
    cases: list[dict],
    agent_fn: Callable[[str], AgentRun],
    k: int,
    output_path: Path,
    label: str,
    agent_name: str,
    model: str,
    resume: bool = False,
    delay_s: float = 0.0,
    prices: dict | None = None,
    defaults: dict[str, dict] | None = None,
    log: Callable[[str], None] = print,
) -> dict:
    prices = load_prices() if prices is None else prices
    defaults = tool_defaults() if defaults is None else defaults
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    trials: list[dict] = []
    if resume and output_path.exists():
        previous = json.loads(output_path.read_text(encoding="utf-8"))
        # Re-run infra failures; keep everything else.
        trials = [
            t for t in previous["trials"]
            if t.get("error_type") != "infra"
        ]

    done = {(t["case_id"], t["trial"]) for t in trials}
    report = {
        "label": label,
        "agent": agent_name,
        "model": model,
        "k": k,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "trials": trials,
        "summary": {},
    }

    for case in cases:
        for trial in range(1, k + 1):
            if (case["id"], trial) in done:
                continue

            record = run_trial(
                case, trial, agent_fn, label, model, prices, defaults
            )
            trials.append(record)

            status = "PASS" if record["passed"] else "FAIL"
            if record["error_type"] == "infra":
                status = "INFRA"
            log(
                f"[{status}] {case['id']} trial {trial}/{k} "
                f"({record['latency_s']:.1f}s, {record['tool_calls']} tools)"
                + (f" {record['suggested_label']}" if not record["passed"] else "")
            )

            report["summary"] = summarize(trials, k)
            output_path.write_text(
                json.dumps(report, indent=2, default=str) + "\n",
                encoding="utf-8",
            )

            if delay_s:
                time.sleep(delay_s)

    report["summary"] = summarize(trials, k)
    output_path.write_text(
        json.dumps(report, indent=2, default=str) + "\n",
        encoding="utf-8",
    )

    return report
