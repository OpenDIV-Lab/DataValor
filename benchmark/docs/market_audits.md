# How to use the market audits

## Replay Figure 1 in under a minute

From the extracted archive, activate the README environment and set PYTHONPATH as shown there.

~~~bash
python -B code/benchmark/scripts/overlap_trial.py studies --trace 43-63102 4 50 banzhaf fixed
python -B code/benchmark/scripts/overlap_trial.py studies --verify
python -B code/benchmark/scripts/overlap_checks.py studies --verify
~~~

Look up the two winning sets under outcomes. IDs 4 and 8 belong to owner 4. Divide each score numerator by its corresponding denominator. The seller keeps 167/7808 = (163+171)/15616, earns one extra payment and displaces seller 3. The model improves on validation by one hit but loses four test hits. Both returning license buyers and one entrant now lose money. This case illustrates the mechanism and was selected after evaluation. Replace the game, owner (0–7), shared percent (0, 50, 90 or 100), rule (banzhaf or shapley) and eligibility (fixed or positive) to inspect other examples. The mask sets bit j for each paid listing j. Each listed outcome has equal probability.

## What to compare

The unit is one owner changing its offer in one split of one source. The comparison holds the available records fixed and varies the way the seller lists them. See studies/audit_v1/overlap_plan.json. For the primary contrast use the 18 source pairs in overlap_results.json, blocks, banzhaf_50_fixed and shapley_50_fixed. Each gain is the fraction of the 24 owner opportunities with a strict increase in expected payments. Other means give changes per opportunity, with accuracy in percentage points. Resample sources together. The sign test concerns direction and the percentile interval concerns mean size. These sources recur in the exact-copy study. The different numbers of sellers make its rates a separate comparison.

To test a repair, combine both scores after valuation and rank the eight owners. In overlap_checks.json, pooled_changed counts opportunities where any expected payment differs from the original vector. Early merging restores the original coalition table by construction when identity and row membership are known. This intervention requires an ownership check. A shared row alone gives no proof of common ownership.

For raw reconstruction use the ZIPs named by UCI ID in uci_receipt.json. Run overlap_games.py studies ZIP_DIRECTORY --verify and overlap_checks.py studies --raw ZIP_DIRECTORY --verify from the same environment using the script paths above. The first rebuilds all hit tables. The second recomputes validation hits at half overlap via direct neighbor searches, repeats with two alternative learners and checks each task's gains using separate score and payout routines. Compressed hit tables suffice for both offline replays. The two alternatives test seller payments only. Linked license rates and asks come from code/benchmark/configs/linked_v1.json. License value uses nonnegative accuracy improvement over the training majority predictor. A loss means that test value falls below payment.

| Decision | Independent unit and simulated input | Read first | Scope |
|---|---|---|---|
| When to merge exact copies | 18 UCI classification tasks, six simulated sellers | receipts.json and receipts.csv | Compare each seller's expected payments under the same cutoff ties. |
| Whether a purchasing rule transfers | 13 tasks, eight clustered sellers, eight transformed price profiles from five platforms | coupling.json and coupling.csv | Hold prices fixed and vary their relationship to validation quality. |
| Whether to give a discount | 12 regression tasks, 432 simulated licensing markets | fallback.json | Require unchanged sales in each market. Retain separate pricing where matching fails. |
| Which method pairs separate | 18, 13 and 12 tasks in the respective studies | transport.json | Additional comparisons using the original method pairs. The original frozen tests retain their own populations. |

## Reproduce the additional analyses

Run these commands from the extracted package with the environment in README.md. The first command uses only the Python standard library.

    python -ISB code/benchmark/scripts/receipt_sensitivity.py studies --verify
    python -B code/benchmark/scripts/contrast_transfer.py studies --verify
    python -B code/benchmark/scripts/license_fallback.py studies --verify
    python -B code/benchmark/scripts/rank_coupling.py studies --verify

From the benchmark source directory replace code/benchmark/scripts with scripts and studies with outputs. The four commands use recorded numerical inputs. To rebuild the valuation scores, first obtain the archives described in the independent classification section, then run the following command. Use the pinned CPU environment with one thread for BLAS and OpenMP.

    python -B code/benchmark/scripts/row_transfer.py studies /path/to/archives --verify

### Seller payments

Each game repeats one seller at a time. We reuse the 64 original coalition utilities and count correct predictions as integers. The receipt checker evaluates the exact marginal interactions, includes every tied subset at the cutoff and stores rational changes in units of a single payment. A positive change is a gross opportunity. The net mean includes sellers who lose a payment. The positive-part mean assumes a seller can choose whether to duplicate with full knowledge of expected receipts. Threshold curves count tasks, and the cost grid counts opportunities with a strictly positive change after subtracting a fixed listing cost. Merging before scoring assumes the duplicate is known. These tests do not evaluate duplicate detection or observed misconduct.

### Procurement and market dependence

For each predictor and split the evaluator ranks the eight sellers by validation accuracy of training on each alone. Neither buyer gets the validation labels. Each row in coupling.csv assigns price ranks from 0 to 7 in increasing validation order. Preserve leading zeros when reading the rank string. One mapping applies across all tasks and price profiles. Every price multiset, feature table and test set stays fixed. A gap is coverage minus rows per dollar in test accuracy points. The affordable subset search uses exact decimal budgets. Coverage maximization uses the original mask tie rule. Ratio ties use seller index. We average widths, models and splits equally, give platforms equal weight and weight their price modes equally within platform. The secondary analysis averages all permutations inside validation ties. The zero correlation subset refers to the two strict rank indices after tie breaking. Extrema describe the chosen finite family and use test scores retrospectively. They are stress tests, not deployable purchasing policies.

### Licensing policy

For each buyer preference setting separately, first use a separate validation half to set bids. Try multipliers from 1 down to 0 by 0.05 on the reused half. Use the first with the same positive number of sales or retain the original orders, including empty markets. Freeze choices before reading realized values. Count losses over all sales and bootstrap 12 task sources together with their markets. This policy uses both validation halves and can be evaluated on every market. The comparison restricted to the common subset of 125 markets answers a different question about varying preferences on identical support.

### Six additional comparisons

The method names and sign directions come from heldout_confirmatory.yaml. Each contrast uses a two-sided exact sign test excluding tied sources. Holm correction covers all six new contrasts together. Source bootstrap intervals describe the mean, while the sign test concerns direction. The panels were previously inspected. The analysis is exploratory.

For valuation each seller's training rows occur once, twice or four times. The score is the original minus new rank divided by five. Smaller signed gains mean less incentive to replicate under this metric. We average six sellers and both replications across three splits per source. Nearest-neighbor distance and training plurality fallback stay fixed. Both volume methods use a common training-only standardized representation projected once to at most six principal components, rounded to seven decimal places before replication. Recomputing the representation after duplication caused cross-environment grid discrepancies in pilot checks. The release fixes preprocessing so only the row multiplicities change.

For procurement we divide achieved feature coverage by the best affordable coverage across 3,744 settings, integrating CGL branches with probabilities 0.6 and 0.4. For trading the model is selected by Shapley with unscaled bids. We divide realized surplus by maximum test-value surplus where positive. We separately retain the unscaled surplus differences over all 216 markets, including those with zero possible gains. A small denominator can change the sign of a pooled comparison.

## Who benefits when a market changes?

Read buyers.json first. Compare separate pricing (old) with a discount on the data used for selection (new). At equal expected sales within each source, fewer buyers lose money overall. Among buyers trading in both cases the loss rate barely moves. This distinction matters if the purpose of a pricing intervention is to protect existing buyers.

## Run from the extracted archive

Use the CPU environment in the top-level README. From its root run

    export PYTHONPATH=code/benchmark/src:code/src OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 OMP_NUM_THREADS=1
    python -B code/benchmark/scripts/buyer_audit.py studies --verify
    python -B code/benchmark/scripts/seller_audit.py studies --verify
    python -B code/benchmark/scripts/agency_replay.py studies --verify

For the source tree run these commands from the repository root, remove code/ from paths and replace studies with benchmark/outputs. Run pytest on benchmark/tests/test_market_audits.py in a development environment for the independent linear program, paired support and accounting checks. The archived inputs support fresh auction and procurement executions. To retrain prediction models use linked_workflow.md and transfer_workflow.md. To rebuild agency.json obtain the 2024 ChileCompra OCDS archive from the URL in chilecompra-2024-source-receipt.json and run agency_inputs.py with that file as argument, redirecting stdout to a fresh JSON file. Compare with the distributed file before replacing inputs.

## Evidence and units

* The agency input uses the compiled release date in February and October 2024. Sum positive active CLP awards per contracting process, retaining the last total per process within the buying unit and month. Require at least 30 processes in each month and no overlapping process identifiers between months for that unit. Output eight midpoint quantiles and counts per buyer ID only. These are proxy costs within one public procurement system. Buyer IDs may share a parent institution or supply chain.
* agency_replay assigns one of 39 feature coverage games by SHA-256 of the buyer ID modulo 39 in filename order. It reuses the same task, seed and ask permutation in both months. All six rules receive the same coverage function at width one. The benchmark divides coverage by the best of all affordable subsets. The 15, 25 and 35 percent budgets have equal weight. The two lotteries use their exact branch weights. The second panel applies the same 39 games to each of eight listing cohorts. Interpolate log price linearly through minimum, quartiles and maximum, then evaluate at eight midpoint quantiles. Compare to the existing compressed profile in price_profiles.json. Divide by median and permute with seed 2137. Average within platforms before averaging the five platforms. Comparisons in resolution.json use strict absolute gaps, with repeat requiring the same sign. No independence of units is assumed.
* seller_audit uses only eight sellers, width one, uniform pairs and equal initial costs at 35 percent budget. Split each market at rank four by size or ask, breaking ties by index. Average the six rules equally and integrate the two lotteries. Give platforms equal weight, then price modes within platform. Selection is per available seller, refusal per selected seller and unpaid commitments per monetary unit offered. Receipt is zero on refusal. The exposures are simulated and descriptive.
* buyer_audit keeps the selected model fixed in a market identified by source, split, predictor, validation side and price scale. Buyer ID is local to that market. The nine counts for each factor are old and new sales, old and new losses, shared sales, shared old and new losses, and losses on entrants and exits. Mix adjacent discount factors to match each source's total expected sales, using only validation orders. Compute shares from pooled counts. A loss means strictly paying more than test value. Local matching describes a controlled comparison using that source's demand. The held-source policy in volume.json addresses transfer.
* The bounds allow every distribution on factors 0 through 1 in steps of 0.05 with one distribution per source. Intersect the probability simplex with the target expected sales constraint. A vertex has one or two positive entries. Sum source-specific extreme loss counts and divide by total sales. Endpoints use test outcomes for sensitivity analysis only. Bounds concern expected counts over market-level randomization. They do not constrain individual market volumes.
* stress.json keys give the buyer value multiplier, number of resellers and cost multiplier. Resellers span 0.5 to 16 geometrically before cost and price scales. Cost changes enter asks before clearing. Each cell pairs both pricing policies on 432 markets. License supply is simulated. Every added panel is exploratory and leaves the original confirmatory tests unchanged.

## Change the auction

Run the following command with the same environment as above.

    python -B code/benchmark/scripts/auction_transfer.py studies --verify

Each auction uses its own separate-pricing volume target within source. Match the same buyer in the same market and, for a randomized mechanism, the same lottery seed. Eight draws approximate the lottery expectation using common random numbers. The identity of shared buyers can depend on that coupling. The script exposes unreachable targets and empty markets before computing a common-support comparison. All 60 source and auction pairs are feasible here. In auctions.json, surplus is discount minus separate-pricing surplus per market. Shared and turnover are contributions in percentage points of all matched sales. Neither is a causal estimate for unmatched customers.

## Hold sales fixed in every market

Run python -B code/benchmark/scripts/preference_audit.py studies --verify to recompute the matched customer IDs from preferences.json and realized.json. The two components are total squared error and squared underprediction error, each averaged over the entire evaluation set and divided by baseline training variance. For an optional refit from the source root run python -B benchmark/scripts/preference_banks.py "$STATSMODELS_DATASETS" benchmark/configs/linked_v1.json benchmark/outputs in a fresh study copy containing linked_v1 and an empty audit_v1. This verifies the reference partitions and scores before exporting error components for the common model and all triples.

The service still selects data by symmetric error. The six buyers weight underprediction at 0.05, 0.20, 0.35, 0.65, 0.80 and 0.95 in increasing or decreasing willingness-to-pay order. Equal weights 0.5 form a negative control. For each market, keep the largest reuse factor that exactly matches positive separate sales. A missing match is outside support. Count a switch if either set of buyer IDs differs. The common panel intersects feasible markets across the three preferences. This changes both the policy and the analysis population from the source-level calibration.

## Try your own paired settlements without installing packages

    python -B code/benchmark/scripts/compare_buyers.py code/benchmark/configs/buyer_example.csv

Replace the example CSV with one row per matched customer per policy. Keep source, market and buyer identifiers stable across before and after. The market identifier should include the product, split and draw. Use pseudonyms. Payment is the customer's total payment and test_value is the realized value in the same units, held fixed for shared buyers. In the example two buyers trade in each policy and one leaves. The loss share falls by 50 percentage points entirely because of the entrant and exit. The command treats unlisted buyers as unmatched, so only use complete settlements. With unequal sales it first divides both loss count changes by final sales, then adds the effect of changing the initial loss count's denominator. The three reported terms sum to the loss-rate difference. This simple tool compares realized ledgers. Use buyer_audit.py to integrate randomized discounts.

## Compare calibration rules on the same markets

    python -B code/benchmark/scripts/same_support.py studies --verify
    python -B code/benchmark/scripts/listing_draws.py studies --verify
    python -B code/benchmark/scripts/branch_check.py studies --verify

The first command recomputes the intersection of markets with positive sales that all three buyer preference designs can match exactly. On that intersection it fits a fresh volume mixture within each source and compares it to choosing the largest feasible multiplier per market. Both use the same separate-pricing comparator. The uncertainty interval for the change between policies resamples the 12 paired sources 10,000 times with seed 134. It conditions on the observed market support.

The second command reruns six procurement methods on 936 samples from eight DaDaDa platform and pricing mode cohorts. Each sample draws eight positive listing prices without replacement within the draw. Subsequent draws can reuse prices. Each cohort has 117 draws, three per feature game. Median-normalized price ratios are assigned in a fixed permutation of the random sample. The data receipt gives the SHA-256 and download URL. To regenerate in a working copy, replace --verify with the path of the original final_data.csv. Raw products, descriptions and provider names are excluded. These draws estimate how the benchmark behaves with listed prices. They do not infer the frequency of trades or actual cost shocks.

The final command independently checks the first greedy step and the best affordable singleton against the measured randomized JT outcome. A stop occurs when the first gain per cost winner already exceeds half of the affordable optimum in coverage. For nonnegative normalized coverage, that branch then buys nothing. Subtracting the best singleton score from twice the lottery mean gives the greedy branch outcome. The check verifies the predicted stop indicator on every row.

## Share model fits across many comparisons

    python -B code/benchmark/scripts/shared_queries.py studies --verify
    python -B code/benchmark/scripts/score_schedule.py studies --verify
    python -B code/benchmark/scripts/support_diagnostics.py studies --verify

The first command checks the request lists and their independent lower bounds using only the signed terms of each contrast, without calling a prediction oracle. To generate new lists run it without --verify in a separate working copy. Linear and integer solvers may choose different equivalent optima. A query is one source, split and delivered mask, scored with both predictors. The empty mask has known utility. The score oracle is a callable taking the bank name and mask. score_schedule.estimate requests each selected nonempty score once, substitutes 0.5 for omitted scores and returns the midpoint and maximum absolute error in percentage points. The replay oracle reads archived utility tables. The script checks these intervals against exact answers only after estimation. Tolerances 0.05, 0.1, 0.25, 0.5 and 1 are in percentage points. A dual vector in queries.json allows verification using rational arithmetic even if a solver is unavailable for reoptimization. The lower bound assumes arbitrary scores in [0,1] and unit cost per query.

The third command measures which markets can enter the comparison, recomputes each pricing gap interval, drops each source and enumerates every nonempty subset of five listing platforms. The first method attaining the highest mean is recorded as a deterministic representative in case of ties. All market comparisons beyond the frozen core are exploratory.

## Check the exact minimum with standard Python

    python -ISB code/benchmark/scripts/check_query_proof.py studies

The independent verifier reads the signed weights, one request list and a binary proof tree. No archive of test utilities or external optimization package is needed. The proof applies to the 18 equal-cost comparisons with tolerance 0.1 accuracy point, common known empty fallback, arbitrary nonempty scores in [0,1] and one unit of cost per scored delivery. It establishes a minimum of 488 distinct nonempty deliveries, each scored with both predictors. The earlier relaxation alone yields 487. Each split partitions all integer counts into two exhaustive ranges. At a terminal node the nonnegative rational multipliers give a lower bound for every feasible choice in that range. The 32 leaves cover all binary query lists.

To verify the same certificate with the numerical planner, run python -B code/benchmark/scripts/split_proof.py studies --verify. Without --verify the script attempts to construct a new certificate for this specific panel. Use a scratch copy for regeneration. The proof search is an offline planning cost, and the count does not measure elapsed time.

## Compare two deterministic rules on new purchasing units

Run `python -B scripts/replicate_units.py outputs --verify`. To regenerate the inputs run `python -B scripts/new_units.py PATH_TO_CHILECOMPRA_2024_JSONL_GZ outputs > /tmp/november.json` and compare with `outputs/audit_v1/november.json`. In the complete bundle use `code/benchmark/scripts` for scripts and `studies` for outputs.

After inspecting February we selected deterministic CGL versus JT Greedy TM at a 15% budget. We wrote replication_plan.json before extracting November. Exclude all 678 earlier buyers. Keep IDs with at least ten distinct November processes with active positive CLP awards. Use the same eight within-unit quantiles, hashed game assignment and affordability oracle as agency_replay. Randomly permute the amounts before applying the common seller ordering, once per listed seed. Only the specified budget contributes. Average assignments within unit and sample 13 whole task sources with replacement for a descriptive interval. The unit is a buyer ID, which may share a parent agency. The experiment tests transfer across new price profiles on existing tasks. It uses simulated asks and measures coverage, with no direct inference about accuracy or willingness to sell. The original frozen tests are unchanged.

## When a stable score leads to an extra payment

Run `python -B scripts/identity_slots.py outputs --verify`. The six original data bundles are distinct. An owner lists the same bundle under a seventh ID. In each coalition the evaluator uses each bundle once. Score on validation, take the top two, three or four IDs at a unit price each, and average uniformly over cutoff ties within 1e-12. Expected receipts sum both IDs. We also remove one duplicate ID after scoring and refill by rank. Merging before scoring recovers the original game exactly. Compare receipts within owner and test utility on the resulting distinct bundles. Results use 72 games from 12 sources. Each of 432 opportunities per rule and budget gives a different owner the option to duplicate, holding all others fixed. One seller's gain measures gross receipts before identity costs. The test score change is conditional on that gain. These are counterfactual opportunities with known duplicate identities.

## Independent classification transfer

We fixed the two source-level hypotheses and design in `independent_plan.json` locally before fitting. The archive receipt fixes 18 included tables from 35 candidate entries and gives every exclusion. The data panel is purposive. The hypotheses target variation across these tasks, with independent source signs as the inferential assumption. Seeds and sellers remain within source. The ten percent threshold is an operational screen. With eighteen opportunities it means at least two. Sources without a profitable duplicate are reported in full. All offers, seller identities and purchases are simulations.

Run `python -B scripts/independent_identity.py outputs --verify` for offline evaluation. Rebuilding the games requires the public source ZIPs at the URLs in `outputs/audit_v1/uci_receipt.json`, saved as ID.zip, and gzip for .Z members. Follow each dataset's terms at https://archive.ics.uci.edu/dataset/ID before retrieval. This package provides aggregate utilities and provenance. The full rebuild command is `python -B scripts/independent_games.py outputs /path/to/archives --verify`. In the offline bundle substitute code/benchmark/scripts for scripts and studies for outputs.

After removing incomplete rows, use a seeded permutation, up to 480 examples, and floor cuts at 60 and 80 percent. Numeric codes remain numeric. String columns use training-only indicators. Standardization uses the full training pool for the evaluator. Shuffle then deal rows cyclically to six owners. Three nearest neighbors use Euclidean distance, breaking distance ties in training order and vote ties by smallest label. The empty choice predicts the training plurality. A buyer purchases three slots. Every coalition containing either copy trains on the bundle once. Gross receipts ignore identity costs. Inference uses two-sided sign tests omitting exact ties, Holm adjusted across the pair. Refit and inference are separate. The original frozen panel and its tests remain unchanged.

## How many copies must a reviewer test?

Run `python -ISB code/benchmark/scripts/copy_certificate.py studies --verify` from the archive. This standard-library checker uses all original integer validation counts, a fixed three-slot purchase and symmetric random tie breaking. For each of 324 unilateral scenarios it returns the supremum of the seller's expected payment increase over all positive multiplicities. The field at gives the first maximizing listing count or null for an unattained limit. The field stable_from bounds where all comparisons with rival scores stop changing. Fees apply per extra listing. One listing is always available. The public-score policy uses only the original validation scores. It tries a second listing when half the original score strictly beats the second strongest competing score, assuming the same other offers and scoring data. It is a diagnostic of score disclosure under repeated clearing. It does not estimate actual seller behavior.

## Keep actual listing price and volume paired

Run `python -B code/benchmark/scripts/paired_offers.py studies --verify` for the 624 recorded draws. Add `--raw /path/to/final_data.csv` to verify sampling against the pinned DaDaDa source in studies/audit_v1/dadada_source_receipt.json. From a checkout use scripts and outputs in the benchmark directory.

Use finite positive price and volume, nonempty provider, and at least eight distinct provider names per platform and pricing mode. For each of 39 task splits sample four sets of eight different provider names uniformly within each eligible cohort, then one listing per provider uniformly. Rank the listings by volume and match them to training bundles ranked by row count, randomizing ties. Preserve prices as fractions of their sum. The matched scenario uses that mapping. The control averages all eight cyclic shifts including the original so every seller faces each price once. This isolates rank pairing within the sampled set. The two predictors and two feature widths share the purchase inputs. The analysis weights tasks and platforms equally, then modes within platform equally. Intervals resample the 13 task sources conditional on sampled listings. Volume fields need not measure comparable items across providers. They supply order only. No customer identity or transaction is inferred.

## When does disclosure help a seller?

From the unpacked release run the following offline check.

```sh
python -ISB code/benchmark/scripts/disclosure_trial.py studies --verify
```

The 12 UCI regression tasks here are separate from the 12 licensing tasks. The local plan in studies/audit_v1/disclosure_plan.json records the 12 DOI references, creators, target, exclusions, original CSV URLs, digests and test. It was fixed before fitting. To refit, obtain those UCI files under the source terms, using each numeric source key as the filename (e.g. 1.csv), and run with the supplied environment.

```sh
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -B code/benchmark/scripts/disclosure_trial.py studies --raw /path/to/csv-directory --verify
```

The seller sees last round's scores. Other offers and the evaluation game stay fixed. Each attempted duplicate is evaluated separately. The buyer pays at most three positive offers, one unit each. Repeated wins deliver the original bundle once. Test error is measured in training standard deviations. The common training pool supplies normalization statistics, including the mean target used for a no-data prediction. These are retrospective valuation experiments. Random splits measure interpolation, including on time-indexed tasks.

The primary difference is select minus random per opportunity. The random comparator has the same attempt count in each game and draws uniformly from all sellers. The winner control draws among the original paid sellers, averaging cutoff ties. The exploratory rank_only control spends each source's same total attempt count on uniformly sampled games with a first-ranked seller, averaging ties. rank_timed uses the exact count from each game and chooses the highest ranks. It has access to a decision derived from the scores. Equality with select is structural because the sellers passing the threshold form a prefix of the ranking. Three sources never trigger the rule. Include them in effect averages and omit ties only in the sign test. Compare the all field across source blocks, never the 1,440 individual opportunities as independent draws.

## What changes when the evaluator refreshes the scoring sample?

Run from the extracted package. The last command needs the same 12 pinned UCI CSV files as the previous section.

```sh
python -ISB code/benchmark/reproduction/check_disclosure_expansion.py studies/audit_v1
python -B code/benchmark/scripts/refresh.py studies --verify
OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 python -B code/benchmark/scripts/refresh.py studies --raw /path/to/csv-directory --verify
```

The first checker expands each of 1,440 games from 64 to 128 coalition scores. It independently recomputes Banzhaf scores and enumerates winning sets. The second program freezes the same 51 decisions. It replaces validation with the disjoint test scores for a payment-only sensitivity check. No independent prediction result is claimed on these reused rows. Each possible rival withdrawal has probability one fifth. The output is expected income across all 1,440 opportunities, including abstentions. A new scoring sample leaves 17 gains and 7 losses. This experiment changes the scoring sample, without observing time trends.

The same program evaluates a separate trading question with the local plan in refresh_plan.json. These are new splits of previously inspected sources. Within each split and seller layout, use half the validation sample to choose the best three-seller model and use either that half or the other to price it. Six customers bid a fixed multiple of the improvement over predicting the training mean. The evaluation routine passes only validation scores to clearing. Test scores determine losses afterward. Average within source before testing signs. The primary metric counts losses per market, including empty markets. Inspect sales alongside losses to see whether different buyers account for the gap. The control purchases the first three bundles regardless of scores. There is one prespecified licensing test. All seller refresh comparisons are descriptive.

## Which price information resolves a comparison?

Run this from the unpacked research release.

```sh
python -B code/benchmark/scripts/price_information.py studies --known '01??????'
python -B code/benchmark/scripts/price_information.py studies --verify
```

Use eight positions from cheapest to most expensive. Enter the seller's quality rank from 0 (lowest validation accuracy when used alone) to 7 (highest), or ? for unknown. The first command returns the lowest and highest mean accuracy advantages of feature coverage over rows per dollar, in percentage points, and complete assignments that attain both. This input orientation inverts the columns of coupling.csv. It assumes a common assignment across tasks and profiles, with equal scores ordered by seller ID. Quality ranks require validation access or an external audit.

The second command recomputes all permutations from the 13 tasks and eight price profiles. For each fixed subset of price positions, group permutations by observed ranks. Count a group only if every completion favors the same method strictly. Compare all subsets of equal size. The sensitivity version also requires the same sign in every leave-one-task-out mean and in the full mean with validation ties averaged uniformly, taken as separate checks. These finite counts describe the benchmark. They assign no probability to real offers. A positive pooled gap can coexist with losses on individual tasks.

## Are two products available from two suppliers?

This diagnostic uses linked attributes of real listings. It requires no simulated seller partitions or prediction tasks. From the extracted archive run the first command offline. Use the second command to rebuild the derived numeric records from the pinned DaDaDa input cited in dadada_source_receipt.json.

```sh
python -ISB code/benchmark/scripts/supply_pairs.py studies --verify
python -ISB code/benchmark/scripts/supply_pairs.py studies --raw /path/to/final_data.csv --verify
```

Select Datarade one-off products with positive prices. Keep each unique URL once and group by exact category and coverage text. Normalize supplier names by case and surrounding whitespace. The derived file replaces group and supplier names with integer IDs and excludes URLs and descriptions. The main comparison requires a single geographic label, operationalized by absence of a comma. The all comparison keeps full coverage strings intact. The volume check additionally requires both reported volumes to be positive and within a factor of two, a numeric screen that does not harmonize units.

Enumerate distinct pairs within each group. Record both the lowest sum of posted prices and the lowest sum from different provider names. A tie across seller structures counts as ambiguous. A forced same-provider result means every cheapest pair has a common provider name. The premium is relative to the cheapest pair, conditional on strictly positive cost of switching and an available alternative. All figures describe one catalog snapshot. Names do not establish corporate independence. Offers in the same group may differ in quality or scope. Group membership indicates a search result, with no inference about purchases, duplicate content or fulfillment.

## What does removing a listing establish?

Run `python -B code/benchmark/scripts/merge_risk.py studies --verify`. Original fixed tests remain in uci_results.json for reproducibility. The secondary sign test has a structural direction. Give identities a common random priority within ties. Removing a scored identity can remove one win and free at most one place for another identity of the same owner. The number paid to that owner can only stay fixed or decrease. The corrected report uses the paired reduction, with 20,000 task-level percentile bootstrap draws. For the original primary test we also report a conservative two-comparison Bonferroni value.

For the alert decision, define precision as the proportion of alerts that correspond to true duplicates. Model a true alert by a uniform owner and split with one duplicate. Early merging prevents the positive part of the seller's payment gain. Model a false alert by removing a uniformly chosen distinct offer. This seller loses its original payment. The diagnostic assigns equal weight to preventing an extra payment and avoiding a loss to a legitimate seller. It measures seller-side errors, with a fixed three-unit buyer budget. The threshold changes with the mix of alerted sellers and the relative costs. No detector accuracy is assumed. Test accuracy changes for both early and late removal are available separately.

## Are suppliers interchangeable across successive awards?

Run the first command on the packaged buyer-month counts. The second consumes the unmodified 2024 ChileCompra gzip referenced in chilecompra-2024-source-receipt.json. It verifies the archive digest before deriving all counts.

```sh
python -B code/benchmark/scripts/award_order.py studies --verify
python -B code/benchmark/scripts/award_order.py studies --raw /path/to/chilecompra-2024.jsonl.gz --verify
```

Use one active award and one supplier with a positive CLP award value and known buyer and supplier IDs. Keep the first eligible record per OCID. Within buyer and UTC month order by award timestamp and OCID. Include months with at least ten awards spanning two dates. Count consecutive pairs crossing a date boundary. For the null order assign the observed supplier IDs uniformly to the observed positions without replacement. The chance of a match at any boundary is the sum of n_s(n_s-1) over suppliers divided by n(n-1). This keeps observed supplier concentration and calendar spacing fixed. The comparison tests order dependence. It does not infer cancellations, delivery or independent repeat purchase intentions.

Average gaps by month within buyer, then across buyers. Resample buyers 20,000 times. In the top-supplier sensitivity check remove the most frequent supplier per buyer-month, breaking count ties by first appearance, and reapply the same eligibility criteria. Remaining checks include same-day pairs or restrict to December. Derived counts omit all contract, buyer and supplier identifiers. This public procurement proxy shares its source archive with the cost calibration and supplies no additional independent data-market platforms.

## Repeating the core procurement comparisons

Run `python -B code/benchmark/scripts/procurement_bridge.py studies --verify` after the award-order check. The same raw archive reconstruction also regenerates cost quantiles. The current archive excludes the access-pilot dates 2024-03-15 and 2024-04-12 by both release and award date in the recurrence analysis. These exclusions amend the first full-calendar analysis. See bridge_plan.json for the dated scope of this change.

The original procurement task pairs one release day with one validation game. Keep the original two budgets, normalized CLP cost transform, owner order, exact affordable-subset solver, allocation rules, validation-utility ratio and random seeds. Use ten previously studied classification tasks excluding the original three, each matched to one new date in source name order. Each task uses three archived iid logistic splits. Average over runs within task before the two sign tests. This measures repeatability under the same procurement objective with new date pairings. It does not expand the original frozen cohort or establish new platform coverage.

## Inspect individual outcomes without installing software

Open demo/index.html at the archive root. Select one of the 3,456 fixed-slot comparisons. The top panel follows that owner. The bottom panel always shows the planned half-overlap comparison, including the effect of omitting the selected task. Rebuild with python -B demo/build.py . using the archive environment. Compare the rendered example with python -ISB code/benchmark/scripts/check_opening.py studies. Node users can exercise all the view functions with node demo/test.cjs.

## Choose a payment test

Run python -B code/benchmark/scripts/payout_design.py studies --verify for the exploratory fixed-budget sensitivity analysis. It uses the same 432 half-overlap opportunities. For each k from 1 to 6, split three units equally across the top k. The tiered rule pays 1.5, 1 and 0.5. Proportional payment distributes three units in proportion to positive scores, paying equal shares if all are nonpositive. The latter allocates credit across all offers and evaluates payments alone. Pool3 combines the two IDs after scoring and pays the three highest owners. Ties receive the average payout across their ranks. Exact fractions determine gains. The mean change uses payment units, and gain_over_tenth counts increases strictly above 0.1 units.

Compare each schedule with one listing under the same schedule. Use rivals_only to find external effects invisible in the splitting seller's records. In 70 of the 107 altered Banzhaf payment vectors after pooling, only rivals change. Gain incidence alone also misses size. Under proportional pay, the two rules have 332 gains each but only 100 and 255 exceed 0.1. These comparisons reuse sources and are descriptive.

## Follow the purchase through licensing with other models

From the extracted package set PYTHONPATH=code/benchmark/scripts:code/benchmark/src:code/src and limit OMP_NUM_THREADS, OPENBLAS_NUM_THREADS and MKL_NUM_THREADS to 1. Use the README environment.

~~~bash
python -B chain/chain.py studies --verify
python -ISB chain/check_payments.py . > /tmp/datamechbench-payment-audit.json
cmp chain/payments.json /tmp/datamechbench-payment-audit.json
~~~

For the raw rebuild add the directory containing the 18 original UCI archives to the following commands.

~~~bash
python -B chain/rebuild_test.py studies ZIP_DIRECTORY
python -B chain/public.py studies ZIP_DIRECTORY
~~~

The extra study crosses two reference sets, three classifiers, two valuation rules and three customer value scales. Each cell uses the same 18 tasks and three seeds. Pool uses the whole training pool for preprocessing and its majority class when buying nothing. Public reserves the first fifth of shuffled training rows, rounded down, for the feature dictionary, scaling, principal components and majority class. Those examples are excluded from sale. Validation and test examples remain fixed. This comparison changes both access and the available inventory. The reference is simulated. All methods use validation labels for valuation via the evaluator.

The same multiplier scales all customer rates in both bids and realized values. Reseller asks stay fixed. See chain/results.json for the 36 settings and their per-task breakdown. The summary reports per-opportunity mean changes in payment and accuracy points, total changes in sales and losses across all opportunities, counts of increases and decreases in expected owner payment and the sum of probabilities that both listings win. Triple counts owner gains with lower test accuracy and more losing license buyers. Average over cutoff ties within a case before measuring changes. These are paired exploratory comparisons. The rates reuse a common ordering of buyers.

## Stress the seller partition

Open guide.pdf in the package for a one-page map. From the archive root use the README environment with one BLAS and OpenMP thread.

~~~bash
export PYTHONPATH=code/benchmark/scripts:code/benchmark/src:code/src
python -B ownership/run.py .
python -B ownership/partition.py studies ZIP_DIRECTORY
~~~

The first command verifies the released comparisons from counts. The second verifies the hit tables from the original 18 UCI ZIPs. Ownership changes are exploratory. All five panels share seeds and use a three-neighbor classifier. Cyclic assigns shuffled training records in rotation. Random unequal assigns consecutive chunks of the permutation. Sorted assigns consecutive chunks after sorting the training pool by its first principal component, oriented so its largest absolute loading is positive. This produces specialized portfolios without using labels to group sellers. Equal uses eighths. Unequal uses shares of 5, 7, 8, 10, 12, 15, 19 and 24 percent, rounding cumulative boundaries down. Within each portfolio share the first half of rows rounded down, then alternate the remainder. The partition design changes composition as well as overlap membership. These shares illustrate heterogeneity and do not estimate a market distribution.

In ownership/summary.json each summary covers 432 paired opportunities. Both sums probabilities of winning twice. Change gives mean receipt change. Drop counts seller gains with lower test accuracy. Triple adds a rise in losing customers. Larger counts opportunities with more than 480 examples. Raising the cap changes the train, validation and test partitions for 13 tasks. Compare size panels as a sensitivity check. The same tasks recur and pooling the counts would overstate the independent evidence.
