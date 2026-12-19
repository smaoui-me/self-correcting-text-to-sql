# LangGraph workflow review

This review describes the current graph and an incremental design proposal. It does not claim that the proposed refactor has been implemented.

## Current behavior

The graph has five focused nodes: generation, execution, repair, formatting, and graceful failure. Generation and repair invoke the configured model; execution is pure SQLite work; routing is a pure function. One initial execution plus at most two repaired executions is enforced by `retry_count < 3`. Provider failure terminates through `graceful_failure`, successful execution terminates through `format_response`, and exhausted execution failures terminate through `graceful_failure`.

The cycle is therefore bounded and its normal termination paths are reliable. Empty results count as successful execution. Executable but semantically wrong SQL is not repaired because the runtime has no correctness oracle; this is intentional and evaluation must detect it.

## Findings

| Priority | Finding | Consequence |
| --- | --- | --- |
| High | `error_message` and `llm_error` are separate error representations without an explicit workflow status. | A `TypedDict` can represent contradictory combinations such as a result and an execution error, or generated SQL alongside a provider failure. |
| High | `TypedDict` validates neither runtime values nor transition invariants. | Direct node tests or future nodes can create states the router was not designed to interpret. |
| Medium | `retry_count`, `attempts`, and `correction_seconds` describe related facts independently. | A future change can make the counter disagree with attempt history or attach correction latency to the wrong attempt. |
| Medium | `AgentState` combines control data, full results, evaluation history, and model telemetry. | The graph contract is harder to read, and every node appears able to depend on observability fields. |
| Medium | `AgentNodes` owns prompt construction, model observation, database execution, and user formatting. | Individual methods are testable, but extending validation or adding another correction policy increases coupling in one class. |
| Low | The repair limit is a module constant and graph recursion protection is implicit. | Experiments need a separate runner to vary the budget, and the graph contract does not state its recursion limit. |

The fields are not currently redundant: the evaluator and reports use attempt history and model calls. The issue is placement and consistency, not simply field count.

## Proposed incremental architecture

1. Add one explicit status field with a small enum-like `Literal`: `generated`, `execution_failed`, `execution_succeeded`, `provider_failed`, and `exhausted`. Route on status and reject unknown transitions.
2. Replace parallel error fields with a structured failure record containing `stage`, `kind`, `safe_message`, and `retryable`. Keep provider and SQLite failures distinguishable through `kind`.
3. Make an execution attempt the source of truth for SQL, result, safe error, execution duration, and the repair call that produced it. Derive the failed-execution count from attempts or update both in one helper.
4. Group model calls and attempts under an observability record so business nodes depend only on the core workflow fields. Keep plain typed structures; no framework or validation dependency is necessary.
5. Pass `max_corrections` to `build_graph`. Preserve the current default of two corrections and set an explicit LangGraph recursion limit appropriate to that budget.
6. Split prompt construction into small pure functions while retaining the existing five-node graph. Avoid adding planner, critic, or validator nodes until an experiment demonstrates value.

A safe migration would first add status and routing-table tests, then introduce the structured failure, then consolidate attempt accounting. Each step can preserve saved evaluation record formats at the reporting boundary.

## Tests required before implementation is accepted

- Node-level tests for successful and failed generation, execution, repair, formatting, and terminal failure.
- Routing-table tests for every valid status and rejection tests for contradictory state.
- End-to-end traces for zero, one, and two repairs; repair exhaustion; generation failure; repair-provider failure; formatter failure; and empty results.
- Invariant tests that attempt count, correction count, final status, result, and failure cannot disagree.
- A semantic-error test showing that executable wrong SQL still terminates successfully at runtime and is marked incorrect only by evaluation.

Implementation should begin only after this state shape and migration order are approved.
