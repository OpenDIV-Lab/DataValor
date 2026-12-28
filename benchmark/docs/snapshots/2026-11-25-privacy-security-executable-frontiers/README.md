# Privacy/security executable-frontier snapshot

This snapshot closes the iteration that converted the privacy/security research
coverage catalog into executable paper-method panels, threat-model cases,
constraint-aware frontiers, and effect-sized findings.

## Frozen scope

- Literature coverage: 17 privacy-first and 17 security-first primary method
  objects. Privacy has 5 ranked implementations, 5 executable but unranked
  algorithmic cores, and 7 methods still requiring a setting; security has 11
  ranked implementations and 6 methods still requiring a setting. Ranking is
  restricted to complete paper-setting implementations.
- Executable panels: fixed-DP valuation, fixed-budget privacy procurement,
  fixed-accuracy privacy procurement, variance-menu procurement, noisy utility,
  replication attack, and stochastic deletion risk.
- Cases: 3 real owner-contribution cases, 15 utility-noise games, 6 real
  replication cases, 6 deletion-risk games, and 12 privacy-procurement cases
  split across three cost/data-correlation regimes and two contract types.
- Focused run: 312 completed, 0 skipped, 0 failed.

## Frozen findings

The focused run generated five registered descriptive contrasts:

1. Risk-DeRDaVa increased the paired lower-tail downstream utility ratio by
   `0.189583`; this is a tail-oriented decision result, not a universal winner.
2. Positive cost/data association increased within-method query absolute error
   by `0.249486` on matched populations with identical bits, cost multiset, and
   privacy requirements.
3. At epsilon `3` and delta `1e-5`, DP-TKNN improved paired owner-deletion rank
   recovery over private KNN-Shapley by `0.112632` across three real datasets.
4. Weighted Banzhaf at the declared weight reduced clean-rank recovery by
   `0.044444` relative to Data Banzhaf, rejecting a universal robustness claim
   for an arbitrary weight choice.
5. Robust Volume Shapley reduced paired replication reward-share gain by
   `0.101436` across six real-data attack cases.

Frontiers are local to one protected object, threat model, and contract. A row
requires full configured-case coverage, all declared axes, and its paper-native
contract and incentive guardrails. No cross-panel composite score is produced.

`SHA256SUMS` freezes the major implementation, admission, configuration, and
reproduction-manifest files for this iteration. Generated experiment outputs
remain outside version control and can be recreated from
`benchmark/configs/privacy_security_evidence.yaml`.
