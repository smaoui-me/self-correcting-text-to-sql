"""Render a paired correction experiment as a Markdown report."""
import argparse
import json
from pathlib import Path

from src.config import configure_console
from src.correction_experiment import summarize_correction


def _value(value, suffix=""):
    return "N/A" if value is None else f"{value}{suffix}"


def render(report: dict) -> str:
    summary = summarize_correction(report["cases"])
    metadata = report.get("metadata", {})
    lines = ["# Self-correction budget experiment", "",
        f"- Model: `{metadata.get('model', 'not recorded')}`",
        f"- Provider: `{metadata.get('provider', 'not recorded')}`",
        f"- Database SHA-256: `{metadata.get('database_sha256', 'not recorded')}`",
        f"- Dataset SHA-256: `{metadata.get('bank_sha256', 'not recorded')}`",
        f"- Paired observations: {summary['cases']}",
        "- Natural-language formatting is excluded; this report isolates SQL generation, execution, and repair.",
        "", "## Outcomes by repair budget", "",
        "| Repairs allowed | Generation success | Final execution success | Correct result | Rescued | Made worse | Unsuccessful repair attempts | Repair iterations | Mean added latency | Total added tokens | Total added estimated cost |",
        "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for budget in (0, 1, 2):
        item = summary["budgets"][str(budget)]
        cost = item["additional_estimated_cost"]
        lines.append(
            f"| {budget} | {item['generation_successes']}/{item['cases']} | "
            f"{item['final_execution_successes']}/{item['cases']} | "
            f"{item['correct_results']}/{item['cases']} | {item['correct_queries_rescued']} | "
            f"{item['correct_queries_made_worse']} | {item['unsuccessful_correction_attempts']} | "
            f"{item['repair_iterations']} | {item['mean_additional_latency_seconds']:.3f} s | "
            f"{_value(item['additional_tokens'])} | "
            f"{_value(None if cost is None else f'{cost:.8f}')} |"
        )
    failures = summary["repair_failure_breakdown"]
    lines += ["", "## Repair failure breakdown", "",
              f"- Provider failures during repair: {failures['provider_failure']}",
              f"- Repair SQL that still failed execution: {failures['execution_failure']}",
              f"- Repair SQL that executed but returned an incorrect result: {failures['executed_incorrect']}",
              "", "## Interpretation", ""]
    initial = summary["budgets"]["0"]["correct_results"]
    final = summary["budgets"]["2"]["correct_results"]
    if final > initial:
        lines.append(f"- The two-repair budget produced {final - initial} more correct paired outcomes than the initial generation in this run.")
        lines.append("- This is an observed within-run improvement. Repeated runs and uncertainty estimates are required before claiming a general benefit.")
    elif final == initial:
        lines.append("- The two-repair budget did not increase correct outcomes in this run.")
    else:
        lines.append(f"- The two-repair budget produced {initial - final} fewer correct outcomes than the initial generation in this run.")
    lines += [
        "- Repair is triggered only by SQLite execution errors. Executable but semantically incorrect SQL receives no repair opportunity.",
        "- Provider failures remain in every denominator.",
        "- A zero count for queries made worse may be structural: the current workflow never repairs a successful execution.",
        "- Token and cost deltas are N/A unless every relevant call reports usage and both token prices were supplied.", ""]
    return "\n".join(lines)


def main():
    configure_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    source = args.report.resolve()
    if args.output and args.output.resolve() == source:
        parser.error("Output must differ from the JSON source")
    markdown = render(json.loads(source.read_text(encoding="utf-8-sig")))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(markdown, encoding="utf-8")
        print(f"Report: {args.output.resolve()}")
    else:
        print(markdown)


if __name__ == "__main__":
    main()
