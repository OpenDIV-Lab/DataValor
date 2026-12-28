# Privacy/security primary-method benchmark snapshot

This snapshot closes the iteration that replaced generic privacy/security
rankings with literature-qualified privacy-first and security-first mechanism
boards.

## Frozen scope

- 11 privacy-first and 12 security-first primary methods in the admission
  catalog; ordinary methods appear only as named comparators.
- 2 executable private valuation methods: DP-TKNN Shapley and the paper's
  private KNN-Shapley baseline at fixed epsilon/delta.
- 4 executable security-first valuation methods: Data Banzhaf, Beta Shapley,
  Volume Shapley, and Robust Volume Shapley.
- Missing paper-aligned protocols remain `catalogued_requires_setting`; they
  do not receive zero scores or ranks.
- 15 independent utility-noise cases compare against evaluator-held clean
  values, and six replication cases include matched clean/attack pairs.

## Evidence run

`benchmark/configs/privacy_security_evidence.yaml` completed 162/162 runs. The
generated, ignored output reported:

- privacy at epsilon 3 and delta 1e-5: DP-TKNN mean owner-deletion rank
  agreement 0.0179 versus -0.0948 for private KNN-Shapley;
- utility-noise security: Data Banzhaf 0.7956, Data Shapley comparator 0.7689,
  and Beta Shapley 0.6444 mean clean-rank Kendall correlation;
- replication security: Robust Volume Shapley 0.0024 versus Volume Shapley
  0.1038 mean replication reward-share gain (lower is better).

These are finite benchmark findings, not general privacy or security theorems.
The report retains case standard deviations and the exact threat-model text.

## Verification

- repository tests: 256 passed, 1 skipped;
- benchmark tests: 858 passed, 33 skipped;
- reference release manifest: 45 artifacts, 17 frozen reference rows;
- focused evidence: 162 completed, 0 skipped, 0 failed.

`SHA256SUMS` records the core source, catalog, configuration, documentation,
contract, and test files for this iteration. Generated experiment outputs stay
outside the tracked snapshot.

