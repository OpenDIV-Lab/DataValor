# Standard task utility protocol

DataValor uses `TaskUtilityProtocol` to state exactly what “useful data” means
before running contribution valuation. The protocol covers classification,
regression, ranking, generation, retrieval, prediction, decision optimization,
and business-value tasks without turning model performance into a price.

## Contract

Each protocol records:

- stable train and validation split references, with an optional test split;
- one or more metrics, including direction, unit, finite comparison range, and
  aggregation weight;
- the primary metric used by the existing `TaskContext` interface;
- an explicit incumbent or no-data baseline;
- at least one named counterfactual intervention;
- the task family, target, constraints, and protocol version.

`ProtocolUtilityFunction` executes a caller-supplied metric evaluator. It maps
higher-is-better, lower-is-better, and target-is-best metrics to `[0, 1]`, then
forms a weighted standardized utility. Metric values outside their declared
ranges are rejected rather than silently clipped.

```python
from datavalor.core import DataReference
from datavalor.data_value import (
    ProtocolUtilityFunction,
    TaskUtilityProtocol,
    UtilityBaseline,
    UtilityCounterfactual,
    UtilityDataSplit,
    UtilityMetricDirection,
    UtilityMetricSpec,
    UtilitySplitRole,
    UtilityTaskType,
)

protocol = TaskUtilityProtocol(
    protocol_id="churn-v1",
    task_id="customer-churn",
    task_type=UtilityTaskType.CLASSIFICATION,
    objective="predict 30-day churn",
    metrics=(
        UtilityMetricSpec(
            "roc_auc",
            UtilityMetricDirection.HIGHER_IS_BETTER,
            lower_bound=0.5,
            upper_bound=1.0,
            weight=0.8,
        ),
        UtilityMetricSpec(
            "inference_ms",
            UtilityMetricDirection.LOWER_IS_BETTER,
            lower_bound=0,
            upper_bound=100,
            weight=0.2,
            unit="ms",
        ),
    ),
    primary_metric="roc_auc",
    train_split=UtilityDataSplit(
        "train-2026q3",
        UtilitySplitRole.TRAIN,
        data=DataReference("s3://example/train.parquet", "parquet", checksum="..."),
    ),
    validation_split=UtilityDataSplit(
        "validation-2026q4",
        UtilitySplitRole.VALIDATION,
        data=DataReference("s3://example/validation.parquet", "parquet", checksum="..."),
    ),
    baseline=UtilityBaseline(
        "incumbent-v4",
        description="current production model without purchased data",
        metric_values={"roc_auc": 0.72, "inference_ms": 40},
        model_ref="model://churn/v4",
    ),
    counterfactuals=(
        UtilityCounterfactual(
            "without-credit-events",
            intervention="remove the candidate credit-event source and retrain",
            metric_values={"roc_auc": 0.76, "inference_ms": 42},
        ),
    ),
)
```

The metric evaluator receives the selected data-unit IDs and the full protocol,
so it can train against the fixed training split and score against the fixed
validation split. Its output must contain exactly the declared metrics.

```python
def evaluate_metrics(product, selection, protocol, context):
    # Train/evaluate the application model here.
    return {"roc_auc": 0.81, "inference_ms": 38}

utility = ProtocolUtilityFunction(protocol, evaluate_metrics)
task = protocol.as_task_context()
```

The resulting `utility` implements the existing `UtilityFunction` interface.
It can therefore be passed unchanged to `LeaveOneOutValuator`,
`ExactShapleyValuator`, sampling-based Shapley variants, Banzhaf, or compatible
external contribution valuators.

Use `value_contributions_under_protocol()` to attach the protocol version,
task family, split IDs, baseline, counterfactual IDs, and `[0, 1]` utility scale
to a contribution report. `compare_contribution_reports()` then provides
target-level contributions, shares of total utility gain, and each method's
efficiency gap. Reports without a matching protocol identity are rejected,
which prevents results from different task definitions or data splits from
being compared as though they used the same experimental basis.
