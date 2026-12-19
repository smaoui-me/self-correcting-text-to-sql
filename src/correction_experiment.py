"""Paired evaluation of zero, one, and two execution-error repair budgets."""
from __future__ import annotations

from src.agent.nodes import AgentNodes
from src.agent.state import initial_state
from src.evaluation import results_equal


def _usage(calls: list[dict]) -> dict[str, int | None]:
    counters = ("input_tokens", "output_tokens", "total_tokens")
    result: dict[str, int | None] = {}
    for counter in counters:
        values = [call["token_usage"].get(counter) for call in calls]
        result[counter] = sum(values) if values and all(value is not None for value in values) else None
    result["reported_calls"] = sum(call["token_usage"].get("total_tokens") is not None for call in calls)
    result["calls"] = len(calls)
    return result


def _estimated_cost(usage: dict, input_per_million: float | None,
                    output_per_million: float | None) -> float | None:
    if input_per_million is None or output_per_million is None:
        return None
    if usage["input_tokens"] is None or usage["output_tokens"] is None:
        return None
    return (usage["input_tokens"] * input_per_million +
            usage["output_tokens"] * output_per_million) / 1_000_000


def _arm(state: dict, expected: dict, ordered: bool, budget: int,
         repairs_attempted: int, input_cost: float | None,
         output_cost: float | None) -> dict:
    calls = state["model_calls"]
    usage = _usage(calls)
    attempts = state["attempts"]
    execution_success = state["execution_result"] is not None
    return {
        "repair_budget": budget,
        "generation_success": bool(calls and calls[0]["outcome"] == "success"),
        "execution_attempted": bool(attempts),
        "final_execution_success": execution_success,
        "result_correct": results_equal(state["execution_result"], expected, ordered),
        "repairs_attempted": repairs_attempted,
        "repair_executions": max(0, len(attempts) - 1),
        "final_sql": state["generated_sql"],
        "terminal_error": state["llm_error"] or
            ("sqlite_error" if state["error_message"] is not None else None),
        "latency_seconds": sum(call["duration_seconds"] for call in calls) +
                           sum(attempt["execution_seconds"] for attempt in attempts),
        "token_usage": usage,
        "estimated_cost": _estimated_cost(usage, input_cost, output_cost),
    }


def _snapshot(state: dict) -> dict:
    """Copy only mutable containers needed to preserve a budget endpoint."""
    copied = dict(state)
    copied["attempts"] = [dict(attempt) for attempt in state["attempts"]]
    copied["model_calls"] = [dict(call) for call in state["model_calls"]]
    return copied


def run_paired_case(case: dict, database, llm, schema_source,
                    input_cost_per_million: float | None = None,
                    output_cost_per_million: float | None = None) -> dict:
    """Generate once, then observe the same trajectory at repair budgets 0, 1, and 2.

    Repair follows the production trigger: another correction is attempted only
    while SQLite execution fails. Executable but incorrect SQL is not repaired.
    Natural-language formatting is excluded so measurements isolate SQL work.
    """
    expected = database.execute(case["sql"])
    if isinstance(schema_source, str):
        schema, selection_record = schema_source, None
    else:
        selection = schema_source.select(case["question"])
        schema, selection_record = selection.schema, selection.record()

    nodes = AgentNodes(database, llm)
    state = initial_state(case["question"], schema)
    state.update(nodes.generate_sql(state))
    if not state["llm_error"]:
        state.update(nodes.execute_sql(state))

    endpoints = {0: _snapshot(state)}
    repairs = []
    for repair_index in (1, 2):
        if state["llm_error"] or state["error_message"] is None:
            break
        calls_before = len(state["model_calls"])
        attempts_before = len(state["attempts"])
        state.update(nodes.self_correct(state))
        repair_call = state["model_calls"][calls_before]
        if not state["llm_error"]:
            state.update(nodes.execute_sql(state))
        attempt = state["attempts"][attempts_before] if len(state["attempts"]) > attempts_before else None
        if repair_call["outcome"] != "success":
            outcome = "provider_failure"
        elif attempt is None or attempt["error"] is not None:
            outcome = "execution_failure"
        elif results_equal(attempt["result"], expected, case["ordered"]):
            outcome = "correct_rescue"
        else:
            outcome = "executed_incorrect"
        repairs.append({"iteration": repair_index, "outcome": outcome,
                        "model_call": repair_call, "attempt": attempt})
        endpoints[repair_index] = _snapshot(state)

    terminal = _snapshot(state)
    arms = {}
    for budget in (0, 1, 2):
        endpoint_budget = max(key for key in endpoints if key <= budget)
        endpoint = endpoints[endpoint_budget]
        used = endpoint_budget
        arms[str(budget)] = _arm(endpoint, expected, case["ordered"], budget, used,
                                 input_cost_per_million, output_cost_per_million)

    initial_correct = arms["0"]["result_correct"]
    for budget in (0, 1, 2):
        arm = arms[str(budget)]
        arm["correct_queries_rescued"] = int(not initial_correct and arm["result_correct"])
        arm["correct_queries_made_worse"] = int(initial_correct and not arm["result_correct"])
        arm["unsuccessful_correction_attempts"] = sum(
            repair["outcome"] != "correct_rescue" for repair in repairs[:budget]
        )

    record = {
        "id": case["id"], "family_id": case.get("family_id", case["id"]),
        "category": case.get("category", "original"), "question": case["question"],
        "ordered": case["ordered"], "expected_result": expected,
        "arms": arms, "repairs": repairs,
        "initial_attempt": terminal["attempts"][0] if terminal["attempts"] else None,
    }
    if selection_record is not None:
        record["schema_selection"] = selection_record
    return record


def summarize_correction(records: list[dict]) -> dict:
    """Aggregate paired budget endpoints without dropping failed cases."""
    summaries = {}
    for budget in (0, 1, 2):
        arms = [record["arms"][str(budget)] for record in records]
        baseline = [record["arms"]["0"] for record in records]
        token_deltas = []
        costs = []
        for arm, initial in zip(arms, baseline):
            total, initial_total = arm["token_usage"]["total_tokens"], initial["token_usage"]["total_tokens"]
            if total is not None and initial_total is not None:
                token_deltas.append(total - initial_total)
            if arm["estimated_cost"] is not None and initial["estimated_cost"] is not None:
                costs.append(arm["estimated_cost"] - initial["estimated_cost"])
        summaries[str(budget)] = {
            "cases": len(arms),
            "generation_successes": sum(arm["generation_success"] for arm in arms),
            "execution_attempts": sum(arm["execution_attempted"] for arm in arms),
            "final_execution_successes": sum(arm["final_execution_success"] for arm in arms),
            "correct_results": sum(arm["result_correct"] for arm in arms),
            "correct_queries_rescued": sum(arm["correct_queries_rescued"] for arm in arms),
            "correct_queries_made_worse": sum(arm["correct_queries_made_worse"] for arm in arms),
            "unsuccessful_correction_attempts": sum(arm["unsuccessful_correction_attempts"] for arm in arms),
            "repair_iterations": sum(arm["repairs_attempted"] for arm in arms),
            "mean_repair_iterations": (sum(arm["repairs_attempted"] for arm in arms) / len(arms)
                                       if arms else None),
            "mean_additional_latency_seconds": (
                sum(arm["latency_seconds"] - initial["latency_seconds"]
                    for arm, initial in zip(arms, baseline)) / len(arms) if arms else None
            ),
            "additional_tokens": sum(token_deltas) if len(token_deltas) == len(arms) else None,
            "token_delta_coverage": len(token_deltas),
            "additional_estimated_cost": sum(costs) if len(costs) == len(arms) else None,
            "cost_delta_coverage": len(costs),
        }
    failures = {}
    for kind in ("provider_failure", "execution_failure", "executed_incorrect"):
        failures[kind] = sum(repair["outcome"] == kind for record in records
                             for repair in record["repairs"])
    return {"cases": len(records), "budgets": summaries,
            "repair_failure_breakdown": failures}
