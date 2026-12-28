# From buying data to selling access to a model

Suppose a buyer can buy three datasets. A service uses labeled validation examples to choose them. The service then quotes a price for access to the trained model. Can a buyer lose money even if the auction never charges more than the bid? Yes. The bid uses an estimate. The model can deliver less on new examples. Here a loss counts each matched buyer whose payment exceeds the model's value on test data.

## Reproduce without downloading data

From the extracted release root with the environment from README.md run

    export PYTHONPATH=code/benchmark/src:code/src
    export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
    python -B code/benchmark/scripts/replay_linked.py studies/linked_v1

In the source checkout from the repository root use

    export PYTHONPATH=benchmark/src:src
    export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
    python -B benchmark/scripts/replay_linked.py benchmark/outputs/linked_v1

The verifier enumerates shocks from receipts, checks weighted results, validates a digest over the original plan and its inputs and scores the original matches. It recreates orders using only validation.json in a fresh directory. It then repeats split pricing, volume matching and the bootstrap. The --fast flag stops after settlement verification. Archive checksums also cover the score tables. A digest detects changed inputs relative to this release. It supplies no independent timestamp.

## Read the evidence

* configs/linked_v1.json fixes tasks, fields, rates, seeds, units and two primary comparisons. Each source contributes equally. Each key identifies source, seed and predictor. In validation.json, halves.json and test.json, index m encodes the six purchased bundles in binary. Bit j selects seller j. Index zero uses only the common data. Each score is V/(V+MSE) where V is the common training target variance. Multiply differences by 100 for score points. Larger is better.
* orders.jsonl.gz records the chosen sets, receipts and downstream auctions. For each trained product, six distinct license resellers offer one copy each. Buyer values multiply the positive part of the score increase by a rate. settlements.csv averages random draws per configuration. Realized surplus sums test values minus reseller costs for matched pairs, before the upstream fixed purchase cost. Loss share divides total losing buyers by total matches. An empty market contributes zero trades and zero surplus. A share requires positive pooled volume. Use the row-level mask to identify bundles. Averaging mask identifiers has no substantive interpretation.
* summary.json reports the two planned contrasts on 12 sources. Equal source weighting gives a mean effect. The exact sign tests address consistency of direction. Do not count seeds, model fits, matched participants or repeated prices as extra sources.
* pricing.csv swaps validation halves. Compare the same purchased model priced on its selection half and on the other half. Splitting changes volume. volume.csv uses factor -1 for separate pricing and 0 through 1 for same-half discounts. volume.json matches expected volume by mixing adjacent grid points. held_source learns that mix on the other eleven sources. Only trade counts enter calibration. Each market draws a single factor in the mixture, integrated exactly. uncertainty.json recalibrates on every source resample excluding all copies of the held source and reports omissions. These follow-up comparisons are exploratory.
* six.jsonl records a separate classification study. Each row carries original receipts and a histogram of paired delivered masks with counts and test accuracies. six.json reports switch percent, original minus proportional accuracy in points, and the gap conditional on a switch (undefined at zero switches). A cycle connects neighboring prices including the extremes. Each seller has the same marginal exposure as under uniform pairs.
* To try a buyer, add a mask choice in linked_market.value with exactly three bits, extend RULES and rebuild plans in a fresh directory. Keep all validation-only inputs fixed. To change the number of sellers also change the utility table and eligibility checks. For a new auction implement the registry trading interface and check buyer, seller and platform payments separately.

## Refit from source

Use the source environment above with pandas and scikit-learn from the release. Supply the datasets directory from statsmodels 0.14.4, available in the statsmodels distribution. See https://github.com/statsmodels/statsmodels/tree/v0.14.4/statsmodels/datasets for each dataset's description and provenance. Check source terms for the intended use. Raw rows are excluded. The loader reads NAME/NAME.csv except danish_data/data.csv. Compare source_sha256 and partition_sha256 against validation.json. Seven shuffled tasks sample at most 600 complete rows. Grunfeld respects whole years. Macrodata and Danish data use row order. Nile and sunspots use three preceding observations for one-step prediction. The ordered validation halves interleave rows and do not constitute future deployment trials. The row-based partitions do not establish person-level independence. These simulations support method research, with synthetic prices and no individual pricing or eligibility decisions.

    cfg=benchmark/configs/linked_v1.json
    out=$(mktemp -d)
    sha256sum "$cfg" > "$out/design.sha256"
    python -B benchmark/scripts/linked_banks.py "$STATSMODELS_DATASETS" "$cfg" "$out"
    python -B benchmark/scripts/linked_market.py "$cfg" "$out" plan
    python -B benchmark/scripts/linked_market.py "$cfg" "$out" evaluate
    python -B benchmark/scripts/license_audit.py "$cfg" "$out"
    python -B benchmark/scripts/match_volume.py "$cfg" "$out"
    python -B benchmark/scripts/volume_uncertainty.py "$cfg" "$out"

The separate classification refit uses the original thirteen inputs described in transfer_workflow.md. With those local inputs available run

    python -B benchmark/scripts/six_scale.py benchmark/outputs/independent_holdout_v1 "$out/six.jsonl" > "$out/six.json"
    python -B benchmark/scripts/replay_linked.py "$out"

Compare new outputs against the distributed tables before attributing changes to a new method. These studies extend the tasks available for exploration. The original core ranking blocks remain fixed.
