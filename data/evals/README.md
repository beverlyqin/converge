# Eval cases

Each case in `cases.json` runs k times (default 5). A trial passes only if every check the case defines passes, and the agent didn't crash.

```json
{
  "id": "flight_search_jfk_sea_constraints",
  "level": 1,
  "category": "flight_search",
  "input": "The user's message.",
  "expected_tools": [{"name": "search_meetup_options", "args": {"origin_a": "JFK"}}],
  "answer_must_include": [["AUS", "Austin"]]
}
```

| Check | Passes when |
|---|---|
| `expected_tools` | Exactly these tools were called with these arguments. Omitted default arguments are filled in; traveler A/B order doesn't matter. `[]` means no tools. |
| `tool_match: "names"` | With `expected_tools`, compare tool names only. |
| `answer_must_include` | Every item appears in the answer. An item can be a list of alternatives. |
| `answer_must_not_include` | None of these appear in the answer. |
| `must_ask_question` | The answer contains `?`. |
| `max_tool_calls` | At most this many tool calls. |

Levels: **1** one tool or decision, **2** several tools or constraints, **3** (Stage 2) research, plans, replanning.

**Ground truth.** Mock flights cover Nov 13–15, 2026 and Jan 15–17, 2027. January routes, daily counts, and durations come from Delta's real schedule (`backend/data/delta_routes.json`); flight numbers and times are fictional and deterministic. Rebuild with `python -m scripts.demos.fetch_delta_routes` (uses OAG quota) then `python -m scripts.data.generate_mock_flights`. Call the tool directly to see what a correct answer contains:

```bash
python -c "
from backend.app.tools.flight_tools import search_meetup_options as s
print([r['destination'] for r in s.invoke({'origin_a': 'JFK', 'depart_after_a': '2027-01-15T15:00', 'depart_before_a': '2027-01-15T22:00', 'origin_b': 'SEA', 'depart_after_b': '2027-01-15T12:00', 'depart_before_b': '2027-01-15T20:00'})['results']])"
```

**Labeling.** For every failed trial in `data/eval_results/<label>.json`, read the answer and trace, then set `failure_label` to a name from `failure_labels.json`.
