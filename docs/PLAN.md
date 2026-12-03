# Converge v2 plan

Goal: rebuild Converge's agent with the techniques from Columbia's Agentic Engineering
course (COMS W4995, course.nickgu.me), measured against the current agent at every step.

## Ground rules

- Beverly writes the parts that teach the course concepts: graph structure, routing,
  verification checks, sub-agent contracts, eval cases, failure labels, attacks, and
  decision records. Claude writes plumbing: data generators, API wrappers, endpoints,
  frontend, infrastructure, CI. Every Claude-written piece is walked through and reviewed
  before merge, so it can be explained line by line.
- Each step: concept → target and tests → implement → review → `docs/learning-log.md` entry.
- One branch and one PR per step.
- The LLM never computes flight feasibility, connection timing, or ranking. That stays in
  the deterministic engine.
- No live OAG calls in tests or evals. The monthly quota is 1,000 calls.

## Decisions

| Topic | Decision |
|---|---|
| Hard task | Destination research + itinerary-aware weekend plan, backup flights, replanning when a flight fills. Flexible-date search dropped (OAG quota). |
| Research depth | Top-1 destination by default. Light top-3 highlights only when the user asks. |
| Web search | Tavily as an explicit tool (not Gemini built-in grounding), so results can be recorded, replayed, and screened. Weather from Open-Meteo. |
| Traveler interests | Saved traveler profiles in long-term memory (owner + companions such as "sister"), confirmed before saving; in-chat statements override for the current trip. |
| Tracing | LangSmith |
| Resume extras | Real users + feedback log, before/after results table, failure taxonomy, cost engineering, decision records, demo video, share-plan action. Stretch: nightly eval in CI, model comparison. |

## Target architecture

```
chat message + thread_id + user_id
        │
   load_profile ── traveler profiles from long-term memory
        │
      agent ◄──────────────────────────────────────────────┐
      ├─► flight tools (search, backups) ──────────────────┤
      ├─► ask_human (interrupt) ── missing info / approve OAG ┤
      ├─► research fan-out ─► topic sub-agents in parallel ┤
      │      (activities, food, events, weather, transit)   │
      │      └─► merge_check ─► planner (weekend plan) ────┤
      └─► share_plan (.ics / send) ── approval required ───┘
      ▼
    verify ── code checks: flights, policy wording, citations,
      │        event dates inside the trip, no time conflicts
      │       fail → retry with critique (max 2) → honest fallback
      ▼
     END ── state checkpointed per thread; LangSmith trace; cost logged

disruption ("DL300 filled") → resume thread → replan flights → re-plan affected days
```

## Stage 1: Reliable core (week 1)

| Step | Concepts | Claude writes | Beverly writes | Done when |
|---|---|---|---|---|
| 1. Baseline eval | pass@1 vs pass^k; outcome/episode/system evals; failure taxonomy | Expanded mock data; eval runner (pass@1, pass^k, steps, tokens, cost, latency); failure-label schema; compare script | ~20 Level 1–2 cases; failure labels after reading every failed trial | `baseline.json` exists, every failure labeled |
| 2. LangGraph loop | State, reducers, nodes/edges, ReAct as a graph cycle, recursion limit vs budgets, tool errors as observations | API adapter, fake-model fixtures, 3 tests that break the v1 loop | `state.py`, graph wiring, routing functions, budget counters | Eval within noise of baseline; break tests pass |
| 3. Verify gate | Independent checking, Reflexion retries, deterministic checks before LLM judges | `Violation` types, hand-written answer fixtures | Grounding checks, `verify` node, retry/fallback routing | Unsupported-claim rate measured vs baseline |
| 4. Threads, interrupt, approval | Checkpoints, threads, `interrupt()`/resume, re-run safety, least agency | Checkpointer, message/resume endpoints, minimal streaming chat panel | Interrupt node, OAG approval condition | Missing-info case asks; no OAG call without approval |

End of Stage 1: v1 vs v2 results table, decision records 1–2, resume update.

## Stage 2: Research, memory, replanning (week 2)

| Step | Concepts | Claude writes | Beverly writes |
|---|---|---|---|
| 5. Research sub-agents | Isolation, return contracts, `Send` fan-out, reducers at fan-in, compression in sub-agents, effort routing | Tavily search/extract tools, weather tool, record/replay cache, draft `Suggestion` schema | Topic sub-agent subgraph (search/fetch only), fan-out, `merge_check`, deep vs light mode |
| 6. Itinerary-aware plan | LLM composes, code enforces constraints | Time-window helpers | Planner node + prompt; verify checks for citations, dates in window, no overlaps |
| 7. Traveler profiles | Store vs checkpointer, namespaces, confirm-before-write, override precedence, memory poisoning | Store setup, `user_id` plumbing, profile view/delete endpoints | `load_profile`, `remember` tool, 3-thread memory vs no-memory test |
| 8. Backups + replanning | Resuming after external change, plan repair | Mock "flight fills" disruption | Replan entry point, 5+ Level 3 cases |
| 9. Experiment | When parallelism helps | | Single vs multi-agent write-up, light-mode cost check, decision record 3 |

## Stage 3: Hardening and shipping (week 3)

| Step | Claude writes | Beverly writes |
|---|---|---|
| 10. Red team | Poisoned page/chunk fixtures, attack harness, rate limits and budgets on the API, MCP annotations | Threat model, 8+ attacks, prompt/verify defenses, found vs defended + utility cost |
| 11. Cost engineering | Dollar tracking, search cache | Model-routing experiment, cost vs quality plot |
| 12. Share-plan action | .ics generation, send plumbing | Tool definition, approval interrupt, idempotency |
| 13. Ship | Postgres checkpointer/store on Railway, LangSmith, nightly eval (stretch) | 3–5 testers + feedback log, README results story, demo video |
