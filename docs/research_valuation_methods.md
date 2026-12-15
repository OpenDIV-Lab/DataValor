# Research valuation methods

DataValor exposes paper-level data valuation methods through the common
`ContributionValuator` interface. Each method has a machine-readable
`ResearchMethodCard` containing its source, native inputs, complexity,
applicability, assumptions, output semantics, and consistency checks.

The catalog is available through:

```python
from datavalor.data_value import (
    get_research_method_card,
    get_research_method_card_for_component,
    list_research_method_cards,
)

cards = list_research_method_cards()
tracin = get_research_method_card("tracin_cp")
loo = get_research_method_card_for_component("contribution.leave_one_out")
```

## Coverage

| Family | Method and component | Source | Required signals | Time complexity | Suitable use |
|---|---|---|---|---|---|
| Shapley | Exact Data Shapley (`contribution.shapley_exact`) | [Ghorbani & Zou, ICML 2019](https://proceedings.mlr.press/v97/ghorbani19c.html) | coalition utility, fixed validation split | `O(2^n C_utility)` | small owner sets; axiomatic allocation |
| Shapley | TMC-Shapley (`contribution.shapley_tmc`) | [Ghorbani & Zou, ICML 2019](https://proceedings.mlr.press/v97/ghorbani19c.html) | sampled coalition utility, budget, truncation tolerance | `O(P n C_utility)` worst case | approximate Shapley when retraining is expensive |
| Shapley | Exact kNN-Shapley (`contribution.knn_shapley`) | [Jia et al., AISTATS 2019](https://proceedings.mlr.press/v89/jia19a.html) | validation labels and distance-ranked neighbors | `O(m n log n)` including sorting | exact task-specific valuation for kNN classification |
| Influence | Influence Functions (`contribution.influence_function`) | [Koh & Liang, ICML 2017](https://proceedings.mlr.press/v70/koh17a.html) | per-example gradients and inverse-Hessian vector product | `O(C_IHVP + nd)` | differentiable ERM, debugging, approximate deletion effects |
| Gradient | TracInCP (`contribution.tracin_cp`) | [Pruthi et al., NeurIPS 2020](https://proceedings.neurips.cc/paper/2020/hash/e6385d39ec9394f2f3a354d9d2b88eec-Abstract.html) | checkpoints, learning rates, training and validation gradients | `O(nCd)` | SGD-trained models and harmful-example discovery |
| Deletion | Leave-one-out retraining (`contribution.leave_one_out`) | [Data Shapley baseline, ICML 2019](https://proceedings.mlr.press/v97/ghorbani19c.html) | full utility and retrained utility after each deletion | `O(n C_utility)` | direct deletion auditing when retraining is feasible |
| Training dynamics | Dataset Cartography (`contribution.dataset_cartography`) | [Swayamdipta et al., EMNLP 2020](https://aclanthology.org/2020.emnlp-main.746/) | true-class confidence and correctness across epochs | `O(nT)` after one training run | easy, ambiguous, and hard-example diagnosis |
| Information value | Expected Value of Sample Information (`contribution.expected_value_sample_information`) | [Howard, 1966](https://doi.org/10.1109/TSSC.1966.300074) | prior, action utilities, and signal likelihoods | `O(n|S||A||Θ|)` | acquisition and business decisions under uncertainty |
| Surrogate model | DVRL output adapter (`contribution.dvrl`) | [Yoon et al., ICML 2020](https://proceedings.mlr.press/v119/yoon20a.html) | trained DVE probabilities, target reward, model reference | full DVRL training plus `O(n)` import | domain adaptation, robust learning, noisy-sample discovery |

`KNNShapleyValuator`, `InfluenceFunctionValuator`, `TracInValuator`,
`DatasetCartographyValuator`, and `ExpectedValueOfInformationValuator` implement
their source formulas locally without requiring a heavyweight ML dependency.
They consume intermediate signals produced by the caller's training stack.
`DVRLValueAdapter` deliberately does not imitate DVRL training: it imports the
selection probabilities emitted by a trained DVE and requires both its target
reward and a stable model reference. The official implementation is available
in [google-research/dvrl](https://github.com/google-research/google-research/tree/master/dvrl).

## Input and output interpretation

- **kNN-Shapley** sorts the supplied neighbors by distance and applies the exact
  backward recursion from Jia et al.; values are averaged across validation
  items and remain in prediction-utility units.
- **Influence Functions** use `g_trainᵀ H⁻¹ g_validation / n` as the first-order
  validation loss avoided by retaining a training unit. The caller can provide
  a precomputed inverse-Hessian vector product, or an inverse Hessian plus the
  validation gradient.
- **TracInCP** sums `learning_rate × g_trainᵀ g_validation` across checkpoints.
  Positive and negative values are retained because helpful and harmful
  examples are both meaningful.
- **Dataset Cartography** reports mean true-class confidence as the primary
  value and retains variability and correctness as separate components. It is
  a diagnostic coordinate, not a Shapley allocation or monetary value.
- **Expected Value of Sample Information** computes the increase in optimal
  expected decision utility after observing each data signal. It validates the
  prior and every state-conditional signal distribution.
- **DVRL** values are learned DVE selection probabilities in `[0, 1]`; they are
  not silently converted into task utility or currency.

## Consistency tests

The method cards expose the expected consistency checks so benchmark and UI
code can display them. Repository tests cover the corresponding behavior:

- Exact/TMC Shapley: efficiency, symmetry/dummy behavior, deterministic seeds,
  call-budget accounting, and convergence against exact Shapley.
- kNN-Shapley: the published recursive result and validation averaging.
- Influence Functions: zero-gradient dummy behavior, dimension checks, and the
  identity-Hessian case.
- TracInCP: checkpoint additivity, signs, and gradient dimensions.
- Leave-one-out: full-minus-deleted identity and dummy units.
- Dataset Cartography: confidence mean, population variability, correctness,
  bounds, and trajectory agreement.
- Information value: non-negativity, zero value for an uninformative signal,
  and probability normalization.
- DVRL adapter: stable unit mapping, probability bounds, target reward, and DVE
  provenance.

These checks establish formula and interface consistency. They do not claim
that approximations such as influence functions are accurate for every
non-convex model; the method cards retain those assumptions explicitly.
