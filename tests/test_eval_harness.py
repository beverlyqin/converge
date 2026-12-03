from langchain_core.messages import AIMessage

from scripts.evals.harness import AgentRun, check_trial, load_cases, run_eval, run_v1_agent
from scripts.evals.metrics import pass_at_1, pass_hat_k


def trial(case_id, number, passed, error_type=None):
    return {"case_id": case_id, "trial": number, "passed": passed, "error_type": error_type}


def test_pass_hat_k_needs_every_trial_and_ignores_infra_errors():
    trials = [
        trial("a", 1, True), trial("a", 2, True),
        trial("b", 1, True), trial("b", 2, False),
        trial("c", 1, False, error_type="infra"), trial("c", 2, True),
    ]

    assert pass_at_1(trials) == 4 / 5
    assert pass_hat_k(trials, 2) == 1 / 2  # c has only one valid trial


def test_answer_and_tool_checks():
    case = {
        "expected_tools": [{"name": "find_lounges", "args": {"card": "Amex Platinum", "airport": "JFK"}}],
        "answer_must_include": [["AUS", "Austin"]],
        "answer_must_not_include": ["DL999"],
    }
    good = AgentRun("Meet in Austin.", [{"name": "find_lounges", "args": {"card": "Amex Platinum", "airport": "JFK"}}])
    bad = AgentRun("Take DL999.", [{"name": "find_lounges", "args": {"card": "Amex Platinum", "airport": "LGA"}}])

    assert all(check_trial(case, good).values())
    assert check_trial(case, bad) == {
        "no_error": True, "tools": False, "answer_must_include": False, "answer_must_not_include": False,
    }


def test_tool_check_fills_defaults_the_model_omitted():
    expected_args = {
        "origin_a": "JFK", "depart_after_a": "2026-11-13T17:00:00", "depart_before_a": "2026-11-13T23:59:59",
        "origin_b": "SEA", "depart_after_b": "2026-11-13T14:00:00", "depart_before_b": "2026-11-13T20:00:00",
        "max_stops": 1, "max_arrival_gap_minutes": 120,
    }
    called_args = {k: v for k, v in expected_args.items() if not k.startswith("max_")}
    case = {"expected_tools": [{"name": "search_meetup_options", "args": expected_args}]}

    run = AgentRun("ok", [{"name": "search_meetup_options", "args": called_args}])

    assert check_trial(case, run)["tools"] is True


class FakeModel:
    def __init__(self, *responses):
        self.responses = responses
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        return self.responses[min(self.calls, len(self.responses)) - 1]


class FakeTool:
    name = "find_lounges"

    def invoke(self, args):
        return {"lounges": []}


TOOL_CALL = AIMessage(
    content="",
    tool_calls=[{"name": "find_lounges", "args": {"airport": "JFK"}, "id": "1"}],
    usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
)


def test_v1_adapter_counts_tokens_and_records_tools():
    final = AIMessage(content="None found.", usage_metadata={"input_tokens": 30, "output_tokens": 4, "total_tokens": 34})

    run = run_v1_agent("q", model=FakeModel(TOOL_CALL, final), tool_map={"find_lounges": FakeTool()})

    assert (run.answer, run.error, run.model_calls) == ("None found.", None, 2)
    assert (run.input_tokens, run.output_tokens) == (40, 9)
    assert run.trace == [{"name": "find_lounges", "args": {"airport": "JFK"}}]


def test_v1_adapter_classifies_loops_crashes_and_rate_limits():
    class RateLimited:
        def invoke(self, messages):
            raise RuntimeError("429 RESOURCE_EXHAUSTED")

    loop = run_v1_agent("q", model=FakeModel(TOOL_CALL), tool_map={"find_lounges": FakeTool()}, max_model_calls=3)
    crash = run_v1_agent("q", model=FakeModel(TOOL_CALL), tool_map={})  # unknown tool
    limited = run_v1_agent("q", model=RateLimited(), tool_map={})

    assert (loop.error_type, len(loop.trace)) == ("loop", 3)
    assert crash.error_type == "crash"
    assert limited.error_type == "infra"


def test_run_eval_resume_reruns_only_infra_failures(tmp_path):
    cases = [{"id": "a", "level": 1, "input": "q", "answer_must_include": ["yes"]}]
    answers = iter([AgentRun("", [], error="429", error_type="infra"), AgentRun("yes", []), AgentRun("yes", [])])
    output = tmp_path / "run.json"

    def agent(question):
        return next(answers)

    first = run_eval(cases, agent, 2, output, "t", prices={}, log=lambda _: None)
    second = run_eval(cases, agent, 2, output, "t", resume=True, prices={}, log=lambda _: None)

    assert first["summary"]["infra_errors"] == 1
    assert second["summary"]["infra_errors"] == 0
    assert second["summary"]["pass^2"] == 1.0


def test_case_file_loads():
    assert load_cases("data/evals/cases.json")
