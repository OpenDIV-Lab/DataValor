# DataMechBench benchmark overview

Data-market methods must be evaluated as complete mechanisms, and a result is comparable only when the outcome fields, evaluator-held information, and economic constraints required by the claim are observable.

Research object: Data-market rules for owner contribution attribution, budgeted data procurement, and two-sided data trading.

Evaluation subject: A versioned executable mechanism implementation with declared inputs, outputs, source assumptions, and parameter budget.

No cross-track composite ranking is defined; each track answers a different decision question.

| Track | Reference | Extended | Settings |
|---|---:|---:|---:|
| valuation | 6 | 17 | 4 |
| procurement | 6 | 14 | 3 |
| trading | 5 | 13 | 3 |

## valuation: data-contribution-valuation

Which data owners contribute useful information to a fixed downstream task, and how stable is that attribution under data duplication or corruption?

Comparison scope: Owner-level valuation rules that return one finite score per owner.

| Setting | Cases | Primary metrics | Eligible methods |
|---|---:|---|---:|
| V-CONTRIBUTION | 3 | utility_recovery, score_spearman | 17 |
| V-CORRUPTION | 5 | corruption_auroc, utility_recovery | 17 |
| V-UTILITY-NOISE | 15 | noise_clean_rank_correlation | 7 |
| V-REPLICATION-ROBUSTNESS | 27 | utility_recovery | 17 |

Methods: shapley_exact, tmc_shapley, banzhaf_exact, knn_shapley, tnn_shapley, dp_tnn_shapley, dp_knn_shapley, volume_shapley, robust_volume_shapley, beta_shapley, data_oob, ame, shapley_stratified, gradient_cosine, least_core_exact, influence_function, tracin_cp

Guardrails: replication_reward_share_gain, utility_calls

Scope limits:
- Values are conditional on the fixed owner partition, model, utility, and data split.
- A score is not itself a market payment or a causal ownership claim.

## procurement: budget-feasible-data-procurement

Which sellers should a buyer select and pay to maximize data utility under a hard procurement budget?

Comparison scope: Budgeted procurement mechanisms returning seller allocation and, when claimed, auditable payments.

| Setting | Cases | Primary metrics | Eligible methods |
|---|---:|---|---:|
| P-SUBMODULAR | 5 | oracle_ratio, realized_utility | 14 |
| P-ML-ACQUISITION | 3 | oracle_ratio, realized_utility | 14 |
| P-MARKET-CONCENTRATION | 20 | oracle_ratio, realized_utility | 14 |

Methods: generalized_proportional_share, cgl_deterministic, cgl_randomized, jt_greedy_tm, jt_random_tm, jt_random_eom, jt_deterministic_eom, bfm_vm, triple_eagle_randomized, triple_eagle_deterministic, proportional_share, procurement_vcg, uniform_posted_offer, reverse_second_price

Guardrails: budget_violation, seller_ir_violation_count, max_deviation_gain, empirical_report_leakage_ratio_max, adversarial_constraint_failure_rate

Scope limits:
- Truthfulness and approximation claims retain their original valuation assumptions.
- Measured ML utility is an assumption-transfer stress case, not a new theorem domain.

## trading: two-sided-data-trading

How much efficient gain from trade can a two-sided mechanism realize while preserving participant rationality and budget balance?

Comparison scope: Homogeneous single-unit double-auction mechanisms returning matched traders and, when claimed, transfers.

| Setting | Cases | Primary metrics | Eligible methods |
|---|---:|---|---:|
| T-DOUBLE | 9 | gain_from_trade_ratio, trade_count_loss | 13 |
| T-CORRELATED | 3 | gain_from_trade_ratio, trade_count_loss | 13 |
| T-MARKET-THICKNESS | 20 | gain_from_trade_ratio, trade_count_loss | 13 |

Methods: mcafee, trade_reduction, sbba, lottery_muda, vickrey_muda, efficient_clearing, vcg_double_auction, pay_as_bid_double, seller_price_double, midpoint_double, buyer_price_double, random_sampling_double, bilateral_midpoint

Guardrails: individual_rationality, weak_budget_balance, false_trade_count, trading_max_deviation_gain, empirical_report_leakage_ratio_max, adversarial_constraint_failure_rate, adversarial_false_trade_rate

Scope limits:
- Current double-auction cases are homogeneous and single-unit rather than combinatorial licenses.
- Synthetic or calibrated types are not claimed to be observed private reservation values.
