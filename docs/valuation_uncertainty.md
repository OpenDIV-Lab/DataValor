# Valuation uncertainty and stability

DataValor separates a valuation method's point estimate from the evidence about
whether that estimate is dependable. `ValuationUncertaintyAnalyzer` accepts an
ordinary `ValuationReport` or a `ContributionReport` together with repeated
valuation runs, and returns one common uncertainty contract.

## Evidence dimensions

| Dimension | Supplied evidence | Reported statistics |
|---|---|---|
| Confidence interval | valuation reports from bootstrap resamples | percentile interval, bootstrap mean, bootstrap standard error, sign stability, relative interval width |
| Ranking stability | the same bootstrap reports | mean/minimum Spearman correlation and mean top-k overlap against the point ranking |
| Data perturbation | reports after label noise, missingness, feature noise, subsampling, or other declared perturbations | mean/max relative value shift, worst case, mean rank correlation |
| Hyperparameter sensitivity | reports from nearby valuation/model hyperparameters | mean/max relative value shift, worst configuration, mean rank correlation |
| Cross-task transfer | reports for the same targets under other task utility protocols | mean/minimum rank correlation, mean sign agreement, worst task |

The interval is an empirical percentile bootstrap interval. It is not described
as a Bayesian credible interval. The reported standard error is the sample
standard deviation of the bootstrap estimates. `confidence_level` records the
requested percentile coverage, while `reliability_score` summarizes the
available robustness evidence on `[0, 1]`.

## Usage

```python
from datavalor.data_value import (
    UncertaintyThresholds,
    ValuationUncertaintyAnalyzer,
    ValuationUncertaintyEvidence,
    attach_valuation_uncertainty,
)

evidence = ValuationUncertaintyEvidence(
    point_report=point_report,
    bootstrap_reports=tuple(bootstrap_reports),
    perturbation_reports={
        "label_noise_1pct": noisy_label_report,
        "missingness_5pct": missingness_report,
    },
    hyperparameter_reports={
        "regularization_0.1": regularized_report,
        "shapley_budget_2048": larger_budget_report,
    },
    transfer_reports={
        "ranking_task": ranking_task_report,
        "revenue_task": revenue_task_report,
    },
    confidence_level=0.95,
    top_k=10,
    thresholds=UncertaintyThresholds(
        minimum_bootstrap_samples=50,
        minimum_rank_correlation=0.7,
        maximum_relative_sensitivity=0.5,
    ),
)

uncertainty = ValuationUncertaintyAnalyzer().analyze(evidence)
report_with_uncertainty = attach_valuation_uncertainty(point_report, uncertainty)
```

The attachment step preserves every original point estimate, unit, currency,
component, and explanation. It adds the interval and stability fields to each
`ValueEstimate.uncertainty`, and adds the overall reliability summary and
failure conditions to the report diagnostics.

## Reliability interpretation

The score combines only assessed dimensions:

- interval tightness and bootstrap sign stability;
- bootstrap rank correlation and top-k overlap;
- robustness to data perturbations;
- robustness to nearby hyperparameters;
- cross-task rank and sign agreement.

`high`, `medium`, and `low` describe this composite evidence. The level is
forced to `insufficient` when bootstrap samples are below the declared minimum
or when perturbation, hyperparameter, or transfer evidence is absent. A high
score therefore cannot hide an unassessed dimension.

The default failure conditions include:

- `bootstrap_not_assessed` or `bootstrap_samples_insufficient`;
- `bootstrap_interval_too_wide` and `bootstrap_sign_instability`;
- `bootstrap_ranking_instability` and `bootstrap_top_k_instability`;
- `perturbation_not_assessed` or `perturbation_sensitivity_high`;
- `hyperparameter_not_assessed` or `hyperparameter_sensitivity_high`;
- `transfer_not_assessed` or `transfer_ranking_instability`.

Each condition records its dimension, severity, observed value, threshold, and
affected target when applicable. These conditions are intended for quality
gates, benchmark tables, and human review; they do not automatically discard or
reprice an estimate.

## Comparability requirements

All repeated reports must contain the same product, target IDs, units, and
currency as the point report. Non-finite values and target mismatches fail
closed. Cross-task reports may use a different valuation method or task, but
the target identity and output scale must remain comparable. When different
tasks use different native metrics, standardize them first with the
`TaskUtilityProtocol` before running this analysis.
