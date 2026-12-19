# Self-correction budget experiment

## Research question

Does the existing execution-error repair mechanism improve SQL-result correctness enough to justify its latency, token use, and provider cost?

The experiment compares nested repair budgets of zero, one, and two. Each case receives **one initial model generation**. The same trajectory is then observed after the first and second repair opportunities. This paired design prevents a different initial model sample from confounding the repair comparison.

Natural-language formatting is excluded. The experiment measures SQL generation, SQLite execution, and repair only.

## Runtime behavior preserved

Repair follows the production trigger:

1. Generate SQL once.
2. Execute it through the existing read-only `Database` boundary.
3. If SQLite rejects it, request one correction.
4. If the corrected SQL is also rejected, request a second correction.
5. Stop after any successful execution, even when the result is semantically incorrect.

Consequently, the experiment measures execution-error repair. It does not force repair of executable SQL and does not measure semantic verification.

## Metrics

Every selected case remains in every denominator.

| Metric | Definition |
| --- | --- |
| Generation success | Initial model call returned a nonempty response |
| Final execution success | SQL at the budget endpoint produced rows or a valid empty result |
| Correct result | Endpoint result equals the reference result under ordered/bag comparison rules |
| Correct query rescued | Initial result was not correct and the budget endpoint is correct |
| Correct query made worse | Initial result was correct and the budget endpoint is not correct |
| Unsuccessful correction | Repair provider failure, continued SQLite failure, or executable incorrect result |
| Repair iterations | Correction model calls actually attempted under the budget |
| Added latency | Paired endpoint latency minus the zero-repair endpoint latency |
| Added tokens | Paired total-token usage minus zero-repair usage; N/A without complete usage metadata |
| Added cost | Token delta priced with user-supplied per-million-token rates; N/A otherwise |

The current graph never repairs a successful execution. A zero “made worse” count can therefore be structural rather than evidence that repair is harmless.

## Run

Use a small smoke run first:

```powershell
python -m scripts.benchmark_correction `
  --family top_customers `
  --output results/correction-top-customers-run1.json
```

Run all scored cases with repeated, deterministically shuffled case orders:

```powershell
python -m scripts.benchmark_correction `
  --repetitions 3 `
  --seed 20261218 `
  --output results/correction-all-run1.json
```

Cost is estimated only when both prices are explicitly supplied:

```powershell
python -m scripts.benchmark_correction `
  --input-cost-per-million 0.00 `
  --output-cost-per-million 0.00 `
  --output results/correction-priced-run1.json
```

Replace the placeholder rates with the exact rates applicable to the recorded provider and model. The runner does not fetch mutable pricing data.

Generate Markdown without model calls:

```powershell
python -m scripts.report_correction `
  results/correction-all-run1.json `
  --output results/correction-all-run1.md
```

The report states an observed within-run difference when correctness increases. It does not convert one run into a general claim that repair is beneficial. Use repeated runs, paired case-level analysis, and confidence intervals before making that claim.
