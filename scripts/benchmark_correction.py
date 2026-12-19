"""Run a paired zero/one/two-repair Text-to-SQL experiment."""
import argparse
import hashlib
import importlib.metadata
import json
import platform
import random
from datetime import datetime, timezone
from pathlib import Path

from src.config import ROOT, Settings, configure_console, create_llm, create_schema_retriever
from src.correction_experiment import run_paired_case, summarize_correction
from src.database import Database


def main():
    configure_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank", type=Path, default=ROOT / "benchmarks/question_bank.json")
    parser.add_argument("--output", type=Path, default=Path("results/correction-experiment.json"))
    parser.add_argument("--family")
    parser.add_argument("--category")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--repetitions", type=int, default=1)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--input-cost-per-million", type=float)
    parser.add_argument("--output-cost-per-million", type=float)
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    for value in (args.input_cost_per_million, args.output_cost_per_million):
        if value is not None and value < 0:
            parser.error("Token costs must be nonnegative")
    if (args.input_cost_per_million is None) != (args.output_cost_per_million is None):
        parser.error("Supply both input and output token costs, or neither")
    if args.output.exists():
        parser.error("Output already exists; choose another filename")

    bank_path = args.bank.resolve()
    bank = json.loads(bank_path.read_text(encoding="utf-8"))
    cases = [case for case in bank["cases"] if case["scoring"] == "sql_execution"
             and (args.family is None or case["family_id"] == args.family)
             and (args.category is None or case["category"] == args.category)]
    if args.limit is not None:
        cases = cases[:args.limit]
    if not cases:
        parser.error("No SQL cases matched the selected filters")

    settings = Settings.load()
    database = Database(settings.database_path)
    llm = create_llm(settings)
    retriever = create_schema_retriever(settings, database)
    selected = []
    for repetition in range(args.repetitions):
        ordered = list(cases)
        random.Random(args.seed + repetition).shuffle(ordered)
        selected.extend((repetition, case) for case in ordered)
    metadata = {
        "experiment": "paired_correction_budget_v1",
        "design": "One initial generation per case; nested endpoints at 0, 1, and 2 repairs.",
        "formatting_included": False,
        "utc": datetime.now(timezone.utc).isoformat(),
        "provider": settings.provider, "model": settings.model, "temperature": 0,
        "llm_configuration": settings.experiment_metadata(),
        "schema_retrieval_configuration": settings.retrieval_metadata(),
        "database_sha256": hashlib.sha256(database.path.read_bytes()).hexdigest(),
        "bank_sha256": hashlib.sha256(bank_path.read_bytes()).hexdigest(),
        "bank_version": bank.get("version"), "python": platform.python_version(),
        "packages": {name: importlib.metadata.version(name) for name in
                     ("langgraph", "langchain-core", "langchain-groq")},
        "repetitions": args.repetitions, "shuffle_seed": args.seed,
        "input_cost_per_million": args.input_cost_per_million,
        "output_cost_per_million": args.output_cost_per_million,
        "selected_case_ids": [case["id"] for _, case in selected],
        "source_sha256": {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in sorted((ROOT / "src").rglob("*.py"))},
    }
    records = []
    args.output.parent.mkdir(parents=True, exist_ok=True)
    for repetition, case in selected:
        record = run_paired_case(case, database, llm, retriever,
                                 args.input_cost_per_million, args.output_cost_per_million)
        record["repetition"] = repetition
        records.append(record)
        report = {"metadata": metadata, "summary": summarize_correction(records), "cases": records}
        temporary = args.output.with_suffix(args.output.suffix + ".tmp")
        temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(args.output)
        print(f"rep={repetition} {case['id']}: "
              f"correct={[record['arms'][str(i)]['result_correct'] for i in (0, 1, 2)]}")
    print(json.dumps(report["summary"], indent=2))
    print(f"Report: {args.output.resolve()}")


if __name__ == "__main__":
    main()
