"""Evaluate schema selection without calling a language model."""
import argparse
import hashlib
import json
from dataclasses import replace
from pathlib import Path

from src.config import ROOT, Settings, configure_console, create_schema_retriever
from src.database import Database


def render_markdown(report):
    lines = ["# Schema retrieval benchmark", "",
             f"- Database SHA-256: `{report['database_sha256']}`",
             f"- Question-bank SHA-256: `{report['bank_sha256']}`", "",
             "| Strategy | Backend | Top k | Mean table recall | Complete recall | Mean precision | Tables supplied | Schema characters | Schema tokens | Index build | Mean query latency |",
             "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for item in report["comparison"]:
        lines.append(
            f"| {item['strategy']} | {item['ranking_backend']} | {item['top_k']} | {item['mean_table_recall']:.1%} | "
            f"{item['complete_recall_rate']:.1%} | {item['mean_table_precision']:.1%} | "
            f"{item['mean_table_fraction']:.1%} | {item['mean_schema_character_fraction']:.1%} | "
            f"{item['mean_schema_token_fraction']:.1%} | {item['index_build_seconds']:.6f} s | "
            f"{item['mean_retrieval_seconds']:.6f} s |"
        )
    lines += ["", "Gold tables are the tables read by the reference SQL. Complete recall means every gold table was supplied to generation. This retrieval-only benchmark makes no model calls and does not measure final SQL accuracy.", ""]
    return "\n".join(lines)


def evaluate(database, cases, retriever, top_k):
    strategy = retriever.strategy
    records = []
    for case in cases:
        gold = database.referenced_tables(case["sql"])
        selection = retriever.select(case["question"])
        selected = set(selection.selected_tables)
        record = selection.record()
        record.update(
            id=case["id"], question=case["question"], gold_tables=gold,
            table_recall=len(selected.intersection(gold)) / len(gold) if gold else 1.0,
            table_precision=len(selected.intersection(gold)) / len(selected) if selected else 0.0,
        )
        records.append(record)
    return {
        "strategy": strategy,
        "ranking_backend": records[0]["ranking_backend"],
        "embedding_model": retriever.embedder.name if retriever.embedder else None,
        "top_k": top_k,
        "cases": len(records),
        "mean_table_recall": sum(r["table_recall"] for r in records) / len(records),
        "complete_recall_rate": sum(r["table_recall"] == 1 for r in records) / len(records),
        "mean_table_precision": sum(r["table_precision"] for r in records) / len(records),
        "mean_table_fraction": sum(len(r["selected_tables"]) / r["total_tables"] for r in records) / len(records),
        "mean_schema_character_fraction": sum(r["schema_characters"] / r["full_schema_characters"] for r in records) / len(records),
        "mean_schema_token_fraction": sum(r["schema_tokens"] / r["full_schema_tokens"] for r in records) / len(records),
        "schema_tokenizer": records[0]["schema_tokenizer"],
        "index_build_seconds": records[0]["index_build_seconds"],
        "mean_retrieval_seconds": sum(r["retrieval_seconds"] for r in records) / len(records),
        "records": records,
    }


def main():
    configure_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bank", type=Path, default=ROOT / "benchmarks/question_bank.json")
    parser.add_argument("--strategies", nargs="+",
                        choices=["full", "lexical", "embedding", "hash_vector", "dense", "hybrid"],
                        default=["full", "lexical", "embedding"])
    parser.add_argument("--top-k", type=int, default=4)
    parser.add_argument("--output", type=Path, default=Path("results/schema-retrieval.json"))
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be positive")
    if args.output.exists():
        parser.error("Output already exists; choose another filename")
    settings = Settings.load()
    database = Database(settings.database_path)
    bank_path = args.bank.resolve()
    bank = json.loads(bank_path.read_text(encoding="utf-8"))
    cases = [case for case in bank["cases"] if case["scoring"] == "sql_execution"]
    if not cases:
        parser.error("The bank contains no sql_execution cases")
    comparisons = [
        evaluate(
            database,
            cases,
            create_schema_retriever(
                replace(settings, schema_strategy=strategy, schema_top_k=args.top_k),
                database,
            ),
            args.top_k,
        )
        for strategy in args.strategies
    ]
    report = {
        "database_sha256": hashlib.sha256(database.path.read_bytes()).hexdigest(),
        "bank_sha256": hashlib.sha256(bank_path.read_bytes()).hexdigest(),
        "comparison": comparisons,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    markdown_path = args.output.with_suffix(".md")
    markdown_path.write_text(render_markdown(report), encoding="utf-8")
    for item in comparisons:
        print(f"{item['strategy']} ({item['ranking_backend']}): recall={item['mean_table_recall']:.1%}, "
              f"complete={item['complete_recall_rate']:.1%}, "
              f"schema={item['mean_schema_character_fraction']:.1%}")
    print(f"Report: {args.output.resolve()}")
    print(f"Markdown: {markdown_path.resolve()}")


if __name__ == "__main__":
    main()
