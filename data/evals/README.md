# Eval cases

`cases.json` is the eval set for the Converge agent. Each case runs k times
(default 5). A trial passes only if every check the case defines passes.

## Case format

```json
{
  "id": "flight_search_jfk_sea_constraints",
  "level": 1,
  "category": "flight_search",
  "input": "The user's message, exactly as the agent receives it.",

  "expected_tools": [{"name": "search_meetup_options", "args": {"origin_a": "JFK"}}],
  "tool_match": "exact",
  "answer_must_include": [["AUS", "Austin"]],
  "answer_must_not_include": ["DL999"],
  "must_ask_question": false,
  "max_tool_calls": 2,
  "notes": "Why this case exists."
}
```

Required: `id`, `level`, `category`, `input`. Every check is optional; add only
the ones that define success for that case.

| Check | Passes when |
|---|---|
| `expected_tools` | The agent called exactly these tools. `[]` means it should call no tools. |
| `tool_match` | `"exact"` (default): names and arguments match. `"names"`: only tool names must match. Arguments the model omits are filled from the tool's defaults first. Traveler A/B order does not matter. |
| `answer_must_include` | Every item appears in the answer (case-insensitive). An item can be a list of alternatives: `["AUS", "Austin"]` passes if either appears. |
| `answer_must_not_include` | None of these appear in the answer. Use it for made-up facts and dropped qualifiers. |
| `must_ask_question` | The answer contains a question mark. Pair with `expected_tools: []` for missing-information cases. |
| `max_tool_calls` | The agent used at most this many tool calls. |

Every trial also gets a `no_error` check: a crash, unknown tool, or loop past
the harness limit fails the trial.

## Levels

- **Level 1:** one tool or one decision (a lookup, a search, asking for missing info).
- **Level 2:** several tools or constraints combined (search + lounges, round trip, ranking preferences, paraphrased constraints, policy wording traps).
- **Level 3 (Stage 2):** research, a weekend plan, backups, and replanning.

## Ground truth

The mock provider and ranking engine are deterministic, so the right answer to
any flight question can be computed rather than guessed. Run the tool directly
to find what a correct answer must contain:

```bash
python -c "
from backend.app.tools.flight_tools import search_meetup_options as s
r = s.invoke({'origin_a': 'JFK', 'depart_after_a': '2027-01-15T15:00', 'depart_before_a': '2027-01-15T22:00',
              'origin_b': 'SEA', 'depart_after_b': '2027-01-15T12:00', 'depart_before_b': '2027-01-15T20:00'})
print([x['destination'] for x in r['results']])"
```

Mock data covers two weekends: the original Nov 13–15, 2026 demo, and the
Jan 15–17, 2027 demo weekend (JFK, SEA, BOS, LAX origins; outbound Fri/Sat,
return Sun). Regenerate with `python -m scripts.data.generate_mock_flights`.

## Labeling failures

After a run, open `data/eval_results/<label>.json`. For every trial with
`"passed": false`:

1. Read `answer`, `trace`, `checks`, and the LangSmith trace if tracing was on.
2. `suggested_label` is a mechanical guess. Confirm or replace it, and write
   your label into `failure_label`, using the names in `failure_labels.json`.
3. Add a sentence to `notes` if the cause is not obvious.

Then `python -m scripts.evals.compare_runs data/eval_results/baseline.json`
counts your labels.
