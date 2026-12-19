import json
from pathlib import Path

from langchain_core.messages import AIMessage

from scripts.report_correction import render
from src.correction_experiment import run_paired_case, summarize_correction


CASES = json.loads(Path(__file__).with_name("test_dataset.json").read_text(encoding="utf-8"))
CASE = CASES[0]


class ScriptedModel:
    def __init__(self, replies):
        self.replies = iter(replies)

    def invoke(self, messages):
        reply = next(self.replies)
        if isinstance(reply, Exception):
            raise reply
        return AIMessage(content=reply, usage_metadata={
            "input_tokens": 10, "output_tokens": 5, "total_tokens": 15,
        })


def test_paired_budgets_share_initial_generation_and_rescue(database):
    record = run_paired_case(
        CASE, database,
        ScriptedModel(["SELECT Missing FROM Customer", CASE["sql"]]),
        database.schema(), input_cost_per_million=1.0, output_cost_per_million=2.0,
    )
    assert [record["arms"][str(i)]["result_correct"] for i in (0, 1, 2)] == [False, True, True]
    assert [record["arms"][str(i)]["repairs_attempted"] for i in (0, 1, 2)] == [0, 1, 1]
    assert record["arms"]["1"]["correct_queries_rescued"] == 1
    assert record["arms"]["1"]["correct_queries_made_worse"] == 0
    assert record["repairs"][0]["outcome"] == "correct_rescue"
    assert record["arms"]["1"]["token_usage"]["total_tokens"] == 30
    assert record["arms"]["1"]["estimated_cost"] is not None


def test_two_repairs_and_unsuccessful_first_repair(database):
    record = run_paired_case(
        CASE, database,
        ScriptedModel(["SELECT Missing FROM Customer",
                       "SELECT StillMissing FROM Customer", CASE["sql"]]),
        database.schema(),
    )
    assert [record["arms"][str(i)]["result_correct"] for i in (0, 1, 2)] == [False, False, True]
    assert record["arms"]["1"]["unsuccessful_correction_attempts"] == 1
    assert record["arms"]["2"]["repair_executions"] == 2
    assert [repair["outcome"] for repair in record["repairs"]] == [
        "execution_failure", "correct_rescue"]


def test_executable_incorrect_repair_stops_existing_mechanism(database):
    record = run_paired_case(
        CASE, database,
        ScriptedModel(["SELECT Missing FROM Customer", "SELECT 42"]),
        database.schema(),
    )
    assert record["arms"]["1"]["final_execution_success"]
    assert not record["arms"]["1"]["result_correct"]
    assert record["arms"]["2"]["repairs_attempted"] == 1
    assert record["repairs"][0]["outcome"] == "executed_incorrect"


def test_generation_provider_failure_stays_in_all_denominators(database):
    record = run_paired_case(
        CASE, database, ScriptedModel([RuntimeError("provider down")]), database.schema()
    )
    summary = summarize_correction([record])
    for budget in ("0", "1", "2"):
        assert summary["budgets"][budget]["cases"] == 1
        assert summary["budgets"][budget]["generation_successes"] == 0
        assert summary["budgets"][budget]["correct_results"] == 0


def test_report_is_evidence_bounded(database):
    record = run_paired_case(
        CASE, database,
        ScriptedModel(["SELECT Missing FROM Customer", CASE["sql"]]),
        database.schema(),
    )
    text = render({"metadata": {"model": "test", "provider": "scripted"}, "cases": [record]})
    assert "observed within-run improvement" in text
    assert "before claiming a general benefit" in text
    assert "Provider failures remain in every denominator" in text
