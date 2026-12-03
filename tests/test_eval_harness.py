import json

import pytest
from langchain_core.messages import AIMessage

from scripts.evals.harness import (
    AgentRun,
    check_trial,
    load_cases,
    run_eval,
    run_v1_agent,
    suggest_label,
    tool_defaults,
    trial_cost,
)
from scripts.evals.metrics import pass_at_1, pass_hat_k, summarize


# --- metrics ---------------------------------------------------------------

def trial(case_id, number, passed, error_type=None, level=1):
    return {
        "case_id": case_id,
        "trial": number,
        "passed": passed,
        "error_type": error_type,
        "level": level,
        "latency_s": 1.0,
        "model_calls": 2,
        "tool_calls": 1,
        "input_tokens": 100,
        "output_tokens": 20,
        "cost_usd": None,
    }


def test_pass_hat_k_requires_every_trial_to_pass():
    trials = [
        trial("a", 1, True), trial("a", 2, True), trial("a", 3, True),
        trial("b", 1, True), trial("b", 2, False), trial("b", 3, True),
    ]

    assert pass_at_1(trials) == 5 / 6
    assert pass_hat_k(trials, 3) == (0.5, 2)


def test_pass_hat_k_never_exceeds_pass_at_1():
    trials = [
        trial("a", 1, True), trial("a", 2, False),
        trial("b", 1, False), trial("b", 2, True),
    ]

    pass_k, _ = pass_hat_k(trials, 2)

    assert pass_k == 0.0
    assert pass_k <= pass_at_1(trials)


def test_infra_errors_are_excluded_from_metrics():
    trials = [
        trial("a", 1, True),
        trial("a", 2, False, error_type="infra"),
        trial("a", 3, True),
    ]

    assert pass_at_1(trials) == 1.0
    assert pass_hat_k(trials, 2) == (1.0, 1)
    assert pass_hat_k(trials, 3) == (None, 0)
    assert summarize(trials, 2)["infra_errors"] == 1


# --- checks ----------------------------------------------------------------

def run_with(answer="", trace=None, error=None, error_type=None):
    return AgentRun(
        answer=answer,
        trace=trace or [],
        error=error,
        error_type=error_type,
    )


def test_answer_checks_support_alternatives_and_forbidden_text():
    case = {
        "answer_must_include": [["AUS", "Austin"], "DL123"],
        "answer_must_not_include": ["DL999"],
    }

    good = check_trial(case, run_with("Meet in Austin on DL123."))
    bad = check_trial(case, run_with("Meet in Austin on DL999."))

    assert all(good.values())
    assert bad["answer_must_include"] is False
    assert bad["answer_must_not_include"] is False


def test_tool_check_fills_omitted_default_arguments():
    case = {
        "expected_tools": [{
            "name": "search_meetup_options",
            "args": {
                "origin_a": "JFK",
                "depart_after_a": "2026-11-13T17:00:00",
                "depart_before_a": "2026-11-13T23:59:59",
                "origin_b": "SEA",
                "depart_after_b": "2026-11-13T14:00:00",
                "depart_before_b": "2026-11-13T20:00:00",
                "max_stops": 1,
                "max_arrival_gap_minutes": 120,
            },
        }],
    }
    # The model left out max_stops and the arrival gap, which have these defaults,
    # and listed the travelers in the other order.
    trace = [{
        "name": "search_meetup_options",
        "args": {
            "origin_a": "SEA",
            "depart_after_a": "2026-11-13T14:00",
            "depart_before_a": "2026-11-13T20:00",
            "origin_b": "JFK",
            "depart_after_b": "2026-11-13T17:00",
            "depart_before_b": "2026-11-13T23:59",
        },
    }]

    checks = check_trial(case, run_with("ok", trace), tool_defaults())

    assert checks["tools"] is True


def test_names_only_tool_match_and_no_tool_cases():
    names_case = {
        "tool_match": "names",
        "expected_tools": [{"name": "find_lounges", "args": {}}],
    }
    ask_case = {"expected_tools": [], "must_ask_question": True}

    assert check_trial(
        names_case,
        run_with("ok", [{"name": "find_lounges", "args": {"card": "x", "airport": "JFK"}}]),
    )["tools"] is True

    guessed = run_with("Try Austin.", [{"name": "search_meetup_options", "args": {}}])
    checks = check_trial(ask_case, guessed)

    assert checks["tools"] is False
    assert suggest_label(ask_case, guessed, checks) == "failed_to_ask"


def test_suggested_labels():
    case = {"expected_tools": [{"name": "find_lounges", "args": {"card": "Amex Platinum", "airport": "JFK"}}]}

    wrong_args = run_with("ok", [{"name": "find_lounges", "args": {"card": "Amex Platinum", "airport": "LGA"}}])
    wrong_tool = run_with("ok", [{"name": "get_lounge_policy", "args": {}}])
    crashed = run_with("", [], error="KeyError: 'x'", error_type="crash")

    assert suggest_label(case, wrong_args, check_trial(case, wrong_args)) == "bad_arguments"
    assert suggest_label(case, wrong_tool, check_trial(case, wrong_tool)) == "wrong_tool"
    assert suggest_label(case, crashed, check_trial(case, crashed)) == "crash_or_loop"


def test_trial_cost_needs_both_prices():
    run = AgentRun(answer="", trace=[], input_tokens=1_000_000, output_tokens=500_000)
    prices = {"m": {"input_per_million_usd": 0.1, "output_per_million_usd": 0.4}}

    assert trial_cost(run, "m", prices) == pytest.approx(0.3)
    assert trial_cost(run, "unknown", prices) is None


# --- v1 adapter ------------------------------------------------------------

class FakeModel:
    def __init__(self, responses):
        self.responses = responses
        self.index = 0

    def invoke(self, messages, *args, **kwargs):
        response = self.responses[min(self.index, len(self.responses) - 1)]
        self.index += 1
        return response


class FakeTool:
    def __init__(self, name, result=None, error=None):
        self.name = name
        self.result = result
        self.error = error

    def invoke(self, args):
        if self.error:
            raise self.error
        return self.result


def tool_call(name, call_id="1"):
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "args": {"airport": "JFK"}, "id": call_id}],
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
    )


def test_v1_adapter_records_tokens_calls_and_trace():
    model = FakeModel([
        tool_call("find_lounges"),
        AIMessage(content="Centurion Lounge.", usage_metadata={"input_tokens": 30, "output_tokens": 4, "total_tokens": 34}),
    ])

    run = run_v1_agent(
        "lounges at JFK?",
        model=model,
        tool_map={"find_lounges": FakeTool("find_lounges", result={"lounges": []})},
    )

    assert run.error is None
    assert run.answer == "Centurion Lounge."
    assert run.model_calls == 2
    assert (run.input_tokens, run.output_tokens) == (40, 9)
    assert [call["name"] for call in run.trace] == ["find_lounges"]


def test_v1_adapter_stops_a_loop_that_never_ends():
    model = FakeModel([tool_call("find_lounges")])  # always asks for a tool

    run = run_v1_agent(
        "loop forever",
        model=model,
        tool_map={"find_lounges": FakeTool("find_lounges", result={})},
        max_model_calls=4,
    )

    assert run.error_type == "loop"
    assert run.model_calls == 4
    assert len(run.trace) == 4


def test_v1_adapter_survives_unknown_tools_and_tool_errors():
    unknown = run_v1_agent(
        "q",
        model=FakeModel([tool_call("book_flight")]),
        tool_map={"find_lounges": FakeTool("find_lounges")},
    )
    failing = run_v1_agent(
        "q",
        model=FakeModel([tool_call("find_lounges")]),
        tool_map={"find_lounges": FakeTool("find_lounges", error=ValueError("bad airport"))},
    )

    assert unknown.error_type == "crash"
    assert unknown.trace == [{"name": "book_flight", "args": None, "error": "unknown tool"}]
    assert failing.error_type == "crash"
    assert "bad airport" in failing.trace[0]["error"]


def test_rate_limit_errors_are_infra_not_agent_failures():
    class RateLimitedModel:
        def invoke(self, *args, **kwargs):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    run = run_v1_agent("q", model=RateLimitedModel(), tool_map={})

    assert run.error_type == "infra"


# --- end to end ------------------------------------------------------------

def test_run_eval_writes_results_and_resume_reruns_infra_failures(tmp_path):
    cases = [
        {"id": "ok", "level": 1, "category": "x", "input": "a", "answer_must_include": ["yes"]},
        {"id": "flaky", "level": 2, "category": "x", "input": "b", "answer_must_include": ["yes"]},
    ]
    output = tmp_path / "run.json"
    calls = {"b": 0}

    def agent(question):
        if question == "b":
            calls["b"] += 1
            if calls["b"] == 1:
                return run_with(error="429", error_type="infra")
            return run_with("no")
        return run_with("yes")

    common = dict(
        cases=cases, agent_fn=agent, k=2, output_path=output, label="t",
        agent_name="fake", model="m", prices={}, defaults={}, log=lambda _: None,
    )

    first = run_eval(**common)
    assert first["summary"]["infra_errors"] == 1

    second = run_eval(**common, resume=True)
    summary = second["summary"]

    assert summary["infra_errors"] == 0
    assert summary["valid_trials"] == 4
    assert summary["pass@1"] == 0.5
    assert summary["by_level"]["1"]["pass^2"] == 1.0
    assert summary["by_level"]["2"]["pass^2"] == 0.0
    assert json.loads(output.read_text())["trials"][0]["failure_label"] is None


def test_case_file_is_valid():
    cases = load_cases("data/evals/cases.json")

    assert all(case["level"] in (1, 2, 3) for case in cases)
