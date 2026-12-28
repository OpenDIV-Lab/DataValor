# Which purchase is worth the budget?

From the source checkout, use the benchmark environment and run:

```bash
PYTHONPATH=benchmark/src:src python benchmark/scripts/replay_transfer.py benchmark/outputs
```

From the extracted distribution, use:

```bash
PYTHONPATH=code/benchmark/src:code/src python code/benchmark/scripts/replay_transfer.py studies
```

The offline replay checks nested membership, test and validation identities, prices, seller sizes, payment protection decisions and summary values. It uses stored subset test scores. The table prints test accuracy in percent for the 15% budget, clustered sellers and two predictors. Gap means maximum coverage minus rows per dollar in points. Omitting each source shows whether any one dataset changes the direction. The second table holds the selected bundle fixed and changes the allocation of spare budget.

## Refit from original inputs

Use the source checkout and prepare the original classification inputs as described in research_workflow.md. Refit into an empty directory. The four runs share six sources and the same validation and test rows for each split. transfer_1920 contains the two full-pool partitions and nested_1152 adds the size-preserving control.

```bash
export PYTHONPATH=benchmark/src:src
out=$(mktemp -d)
for panel in transfer_1920 nested_288 nested_576 nested_1152
do
  python benchmark/scripts/independent_holdout.py --config "benchmark/configs/$panel.yaml" --phase select --study "$out/$panel" --cache "$out/cache-$panel" --workers 4
  python benchmark/scripts/independent_holdout.py --phase evaluate --study "$out/$panel" --cache "$out/cache-$panel"
  python benchmark/scripts/independent_holdout.py --phase verify --study "$out/$panel"
done
python benchmark/scripts/transfer_panel.py "$out" > "$out/transfer.json"
python benchmark/scripts/purchased_only.py "$out" > "$out/purchased.json"
python benchmark/scripts/fallback_sensitivity.py benchmark/outputs/independent_holdout_v1 > "$out/fallback.json"
python benchmark/scripts/protection_frontier.py benchmark/outputs/independent_holdout_v1 "$out/plans.jsonl" > "$out/protection.json"
```

Compare results with benchmark/outputs/transfer_checks_v1. The 31,104 cases include repeated decisions on the same six sources. Model fits can differ slightly across numerical libraries. The nested comparison and sensitivity tests were designed after seeing the original thirteen-source results. The separate purchased-only check re-encodes raw records and trains from the selected bundles. The fallback check assumes access to validation labels. The cost scenario enumerates one affected seller, not observed refusal frequencies. For the original panel, see ownership_workflow.md.

## Headline results on the original 13 sources

Use the same source environment and empty output folder. The following commands reproduce the original baseline comparisons, 32 price permutations, six core mechanisms and the one- and two-seller checks. They use the frozen subset test tables.

```bash
study=benchmark/outputs/independent_holdout_v1
python benchmark/scripts/quantity_sensitivity.py "$study" > "$out/prices.json"
python benchmark/scripts/core_purchases.py "$study" "$out/core.jsonl" > "$out/core.json"
python benchmark/scripts/joint_risk.py "$study" "$out" > "$out/risk.json"
```

The first command produces 0.5272 points for 0.15-both-density. The second writes 12,480 actual mechanism outcomes. The third requires both core.jsonl and plans.jsonl from protection_frontier.py in the output directory. For generalized proportional share the mean test accuracies on two-seller shocks are 62.71% with original receipts and 59.30% paying asks. All comparisons keep reports fixed. The release stores corresponding outputs under transfer_checks_v1.

To separate how much is offered from how it is divided, run the following after core_purchases.py. Rebuilding the majority fallback requires the original inputs. Each pair of shocks is evaluated with three payment vectors. The proportional vector preserves the committed total. The output includes the share of purchases with multiple selected sellers and source-paired intervals.

```bash
python benchmark/scripts/payment_decomposition.py "$study" "$out" > "$out/dec2.json"
```

For generalized proportional share, 3.41 points relative to paying asks splits into 2.13 from preventing an empty delivery and 1.28 from retaining additional bundles. At equal committed spend the difference is −0.08 points.

## Where can redistribution change delivery?

Run this after the three original core files are available. The complete distribution includes the 39 validation-majority scores for offline use. The original inputs are required only to regenerate these scores.

```bash
for b in 35 65
do
  python benchmark/scripts/core_purchases.py "$study" "$out/core$b.jsonl" "0.$b" > "$out/core$b.json"
done
python benchmark/scripts/payment_support.py "$study" "$out" > "$out/support.json"
```

For each of 18 mechanism and budget combinations, multiple is the weighted percentage with at least two selected sellers. different is the percentage of all purchase and shock scenarios in which the delivered subset changes. conditional measures the accuracy gap within these changed scenarios. multi_effect is the accuracy gap across all multi-seller purchases. Undefined conditional values remain null. Intervals resample source means. These are accounting comparisons at fixed reports, before any seller responds to a different payment policy.

## Before fitting a model

An accuracy comparison cannot separate two payment rules if they always deliver the same rows. With a shared predictor and fallback, the average absolute gap in percentage points is bounded by the percentage of different deliveries. For two uniformly affected sellers out of eight and a 10% cost shock, the screen rules out a one-point effect in 12 of 18 mechanism and budget combinations. The threshold is a researcher's choice. No predictive scores enter the screen.

```bash
python benchmark/scripts/delivery_resolution.py "$study" "$out" --verify > "$out/resolution.json"
```

The command uses saved asks and payments, then compares its prediction to the enumeration in support.json. A larger bound only means that the payment rules can in principle lead to detectably different outcomes. A conditional effect among different deliveries describes the specific affected cases. It does not estimate the effect of changing auction rules before bids.

## Independent pre-training command

Run from an extracted distribution. This command generates fresh receipts and computes the 18 bounds. Its only data input is screen_inputs_v1. The directory consists of unlabeled coverage tables, bundle sizes, asks, budgets and case IDs. It contains no model scores, selection masks, validation labels, references or test files. The optional --receipts argument retains per-transaction payments in a new directory.

```bash
PYTHONPATH=code/benchmark/src:code/src python code/benchmark/scripts/screen_payments.py studies/screen_inputs_v1
```

In a source checkout substitute benchmark/src:src, benchmark/scripts and benchmark/outputs. The optional --export-from argument creates a separate copy of the input panel from the original archived cases. Export is a preparation step only. The screen enumerates the 28 pairs separately for each run and stops on any mismatch. For the nonuniform stress checks, a pair has probability proportional to the product of its two asks or the product of its bundle sizes. The uniform formula is checked only for the uniform model.

The earlier delivery_resolution.py supports an optional --verify argument after the two paths to compare against post-evaluation aggregates. This is separate from the pre-training command.

## Random draws and margins

Each case uses four deterministic runs and three seeds for each of two randomized mechanisms. Seeds 13 and 37 replay the single-seller branch and seed 71 runs the greedy branch. We check that repeated branch outcomes match and average the branches with greedy probabilities 0.6 for CGL and 0.5 for JT Random-EOM. The original 37,440 receipts allow an independent check. At half a point, an equal average of seeds would exclude 11 comparisons. Integrating the mechanism probabilities excludes nine. Both approaches exclude 12 at one point. With initial costs of 90% of asks, all 18 have identical delivery after the 10% shock.

From the source checkout with the paths above, reproduce the margin analysis and the larger markets using

```bash
python benchmark/scripts/screen_stability.py "$study" "$out" > "$out/stability.json"
python benchmark/scripts/large_markets.py benchmark/outputs/transfer_1920 "$out/large.jsonl" > "$out/large.json"
```

## Which scores must I request?

From the extracted release run these commands. Use a new directory for each receipt run.

~~~bash
export PYTHONPATH=code/benchmark/src:code/src
work=$(mktemp -d)
python -B code/benchmark/scripts/screen_payments.py studies/screen_inputs_v1 --receipts "$work/offers" > "$work/screen.json"
python -B code/benchmark/scripts/contrast_plan.py studies/screen_inputs_v1 "$work/offers" > "$work/plan.json"
python -B code/benchmark/scripts/contrast_plan.py studies/screen_inputs_v1 "$work/offers" --study studies/independent_holdout_v1 > "$work/scored.json"
~~~

The plan needs no test scores. For each comparison, terms lists a bank, a delivered subset encoded as a bit mask and its signed probability difference. Sum the coefficient times the mean accuracy of the two predictors. Multiply by 100 for percentage points. The last command evaluates this sum on cached scores. For equal starting costs and asks, 608 nonempty bank and subset pairs reproduce all 18 gaps from 918 distinct nonempty possibilities. Mask zero has a known fallback. For a 0.1 point tolerance call schedule(terms) and use 0.5 for omitted unknown scores. Its per-comparison lists together use 538 unique pairs. The ranked sensitivity gives seller j in ascending ask order a margin of j/70 for j from 0 to 7. It models hypothetical dispersion. The bundled contrast.json records both scenarios.

## Cold score requests

The contrast planner validates the full set of case, method and seed tuples against configs/payment_panel.json, including each repeated branch. The optional --panel argument accepts another panel with the same receipt format, seller indexing and deterministic or two-branch lottery design. The included receipt generator implements the six study methods.

From the source checkout, with the original raw data available and the same receipt directory, run

~~~bash
PYTHONPATH=benchmark/src:src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 python -B benchmark/scripts/cold_replay.py benchmark/outputs/screen_inputs_v1 "$work/offers" benchmark/outputs/independent_holdout_v1
~~~

Each arm starts with an empty prediction cache. The measured interval includes scaling, fitting, and prediction. File loading, planning and the subsequent comparison with the archived scores are separate. Timing depends on the host. The three arms rotate order across 39 source and split pairs. A request with one training class uses a constant prediction. All other requests train both learners.

## Scaling the shock and changing the margin order

With the same checkout and receipt paths, run

~~~bash
python -B benchmark/scripts/margin_order.py benchmark/outputs/screen_inputs_v1 "$work/offers" benchmark/outputs/independent_holdout_v1
python -B benchmark/scripts/posted_scale.py benchmark/outputs/transfer_1920 "$work/posted.jsonl"
~~~

The first command reassigns a fixed grid of cost margins in ascending and descending order of the coverage of each seller alone. The second uses the original six larger sources. It contrasts a shock to two sellers with one to a quarter of sellers. It tests delivery under two posted offers, without training any classifiers.

## Time from receipts to reported differences

After generating receipts, run the following from the source checkout with the original datasets. Each index repeats both arms. Even indices score the full deduplicated list first and odd indices start with exact cancellation.

~~~bash
export PYTHONPATH=benchmark/src:src OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
for i in 0 1 2 3
do
  python -B benchmark/scripts/timed_replay.py benchmark/outputs/screen_inputs_v1 "$work/offers" benchmark/outputs/independent_holdout_v1 "$i" > "$work/run-$i.json" &
done
wait
~~~

Both arms validate receipts and build the same comparison table. Both include data loading, scaling, fitting, predicting and aggregating. Compare seconds within each pair. Different host loads change wall time. The archived measurements and all paired scores are in timed.json.

## Add a buyer on the existing panel

From the extracted package with the source path set, run

~~~bash
work=$(mktemp -d)
python -B code/benchmark/scripts/example_buyer.py studies/screen_inputs_v1 "$work/buyer" --study studies/independent_holdout_v1
~~~

Without --study the method only uses visible fields. Change buy(sizes, asks, budget) and NAME to test another deterministic buyer. Return a dictionary from selected integer indices to Decimal payments. The evaluator checks the selected subset and each receipt before scoring. The script generates a new panel configuration, all 3,744 sets of receipts and a signed request list. Keep costs, seller numbering, rows, and splits fixed to reuse the score archive. Changing those rows requires new evaluation banks. Other distributions over random choices require an explicit integration rule.

The illustrative buyer retains 10% of selected asks as a bonus, paid to the largest bundle. Sharing that bonus proportionally instead lets every selected seller cover a 10% increase. On the first multi-seller example sellers 1 and 4 withdraw under the concentrated bonus. Accuracy happens to improve from 94.27% to 96.88%. Across the whole 15% budget panel the direction reverses, averaging −0.92 points for the concentrated bonus. At 35% and 65% the corresponding differences are −2.46 and −2.82 points. This is a worked extension on the simulated cases. It is separate from the six reference mechanisms.

## Keep the mechanism and change the number of sellers

Use the raw classification sources and the original holdout configuration. From the source checkout run

~~~bash
PYTHONPATH=benchmark/src:src OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python -B benchmark/scripts/scale_replay.py benchmark/outputs/independent_holdout_v1 "$work/scale_records.jsonl"
~~~

This reruns generalized proportional share on the same 13 sources, three splits, and eight price cohorts at 35% budget. For a clean comparison use width one and the permuted price assignment only. Split each training pool into eight or sixteen clusters. The sixteen-seller price list repeats the eight original prices before permutation. Costs start either at asks or at a discount of zero to ten percent increasing with ask rank. The simulation pairs each original receipt set with proportional offers of the same total. Every affected pair is counted and both predictors are refitted for every distinct delivered subset. For eight sellers, the refitted scores must match the archived scores. The summaries count fits shared by both cost models once per seller count.
