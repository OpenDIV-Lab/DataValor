# Buying data under a tight budget

With clustered sellers at 15% of total asks, exact coverage reaches 69.88% test accuracy, cheapest first 64.74%, and rows per cost 69.35%. The paired gaps are 5.14 [2.30, 8.29] and 0.53 [−0.31, 1.40] percentage points. Compare spend as well as accuracy. The three methods consume 88.0%, 66.3% and 83.5% of budget. A buyer can test whether knowing bundle size already captures the advantage of an expensive coverage search.

Run from the project root with research dependencies installed. For the distribution, start in code/ and set study_dir to ../studies. Use the source on PYTHONPATH for the updated valuation interface. The base wheel and historical paper evidence retain their original code.

```bash
export PYTHONPATH=benchmark/src:src
study_dir=benchmark/outputs
original="$study_dir/independent_holdout_v1"
matched="$study_dir/size_matched_v1"
output=$(mktemp -d)
python benchmark/scripts/independent_holdout.py --phase verify --study "$matched"
python benchmark/scripts/paired_ownership.py "$original/evaluation/cases.csv" "$matched/evaluation/cases.csv" > "$output/pairs.json"
python benchmark/scripts/payment_replay.py "$original" "$output/receipts.jsonl" > "$output/pay.json"
python benchmark/scripts/purchase_contrasts.py "$output/receipts.jsonl" > "$output/purchase.json"
python benchmark/scripts/price_sensitivity.py "$original" "$matched" > "$output/prices.json"
```

Compare these files to ownership_checks_v1. To recalculate coverage without PCA, first prepare the original inputs as described in research_workflow.md. Then run the following commands to reproduce the representation check and refit the matched control in a fresh directory.

```bash
python benchmark/scripts/full_space.py "$original" > "$output/full.json"
python benchmark/scripts/independent_holdout.py --config benchmark/configs/size_matched.yaml --phase select --study "$output/control" --cache "$output/cache" --workers 4
python benchmark/scripts/independent_holdout.py --phase evaluate --study "$output/control" --cache "$output/cache"
python benchmark/scripts/independent_holdout.py --phase verify --study "$output/control"
```

These exploratory analyses reuse test examples. Each split has one size-preserving shuffle. The 32 permutations vary seller price assignment. Rows, masks, budget levels and prices are nested within sources. The accuracy comparison includes model-specific decisions and both widths. The validation diagnostic uses seller training labels and validation labels. Only the six purchase rules use buyer-visible inputs to select data. Receipt checks assume truthful asks. Use the package's separate incentive audits for strategic reporting.

The public valuation case now clears truth_scores before runner dispatch. This is an API boundary for cooperating adapters. Untrusted code still requires process isolation.

Repeat the matched workflow with size_matched_2.yaml and size_matched_3.yaml using separate study and cache directories. For each, run paired_ownership.py against the same original cases. The three shuffles use seeds 12626 through 12628. To reproduce the single-seller cost shock, run the following from the same environment.

```bash
python benchmark/scripts/reservation_stress.py "$original" "$output/receipts.jsonl" > "$output/shock.json"
```

The shock is simulated after offers are fixed. Each of the eight sellers in turn has cost 1.10 times its ask. If its offer falls short it refuses, the buyer keeps the remaining bundles, and the corresponding fitted subset determines test accuracy. The results average these eight counterfactuals within each case.

For the larger-panel check, repeat the independent_holdout.py workflow with configs/larger.yaml and a fresh study named larger_v1. Run python benchmark/scripts/size_sensitivity.py "$study_dir" to reproduce size.json. On three sources the tight-budget contrast shrinks from 2.57 to −0.05 points for logistic regression and 3.15 to 0.92 for the forest. Both sample size and sampled examples change. The original panel uses up to 480 rows and the larger panel up to 960.

The proportional payment control for exact coverage raises payments by up to 10% while respecting the original budget. In tight clustered cases it promises 93.22% of budget and retains 68.59% accuracy at a simulated 10% cost increase. Without the cushion, any positive increase for a selected seller causes refusal. This makes the original refusal rate equal to the mean fraction of sellers selected.
