"""Source-grounded data valuation methods with machine-readable method cards.

The dependency-free implementations consume paper-native intermediate signals
(neighbors, gradients, checkpoints, training trajectories, Bayesian signal
models, or learned DVE probabilities).  Model training remains the caller's
responsibility so the same valuation code can be used with different ML stacks.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import Any, Mapping, Sequence

from datavalor.core import ComponentSpec, RunContext

from .interfaces import ContributionValuator, UtilityFunction
from .models import ContributionReport, ContributionRequest, ValueEstimate


class ResearchMethodFamily(str, Enum):
    SHAPLEY = "shapley"
    INFLUENCE_FUNCTION = "influence_function"
    GRADIENT = "gradient"
    DATA_DELETION = "data_deletion"
    TRAINING_DYNAMICS = "training_dynamics"
    INFORMATION_VALUE = "information_value"
    SURROGATE_MODEL = "surrogate_model"


@dataclass(frozen=True)
class MethodInputRequirement:
    """One named, externally checkable method input."""

    name: str
    description: str
    required: bool = True


@dataclass(frozen=True)
class ResearchMethodCard:
    """Provenance, requirements, complexity, and scope for one research method."""

    method_id: str
    name: str
    family: ResearchMethodFamily
    paper_title: str
    authors: str
    venue: str
    year: int
    paper_url: str
    repository_url: str | None
    implementation: str
    input_requirements: tuple[MethodInputRequirement, ...]
    time_complexity: str
    space_complexity: str
    applicability: tuple[str, ...]
    assumptions: tuple[str, ...]
    output_semantics: str
    consistency_checks: tuple[str, ...]
    component_name: str


def _inputs(*items: tuple[str, str]) -> tuple[MethodInputRequirement, ...]:
    return tuple(MethodInputRequirement(name, description) for name, description in items)


RESEARCH_METHOD_CARDS = (
    ResearchMethodCard(
        "data_shapley_exact",
        "Exact Data Shapley",
        ResearchMethodFamily.SHAPLEY,
        "Data Shapley: Equitable Valuation of Data for Machine Learning",
        "Amirata Ghorbani and James Zou",
        "ICML",
        2019,
        "https://proceedings.mlr.press/v97/ghorbani19c.html",
        None,
        "existing_native",
        _inputs(
            ("coalition_utility", "utility after retraining on every coalition"),
            ("validation_split", "fixed split and task metric used by the utility oracle"),
        ),
        "O(2^n * C_utility)",
        "O(2^n)",
        ("small data-owner sets", "axiomatic allocation", "interaction-sensitive valuation"),
        ("deterministic coalition utility", "stable unit identity"),
        "Shapley marginal contribution in task-utility units",
        ("efficiency", "symmetry", "dummy", "additivity"),
        "contribution.shapley_exact",
    ),
    ResearchMethodCard(
        "tmc_shapley",
        "Truncated Monte Carlo Data Shapley",
        ResearchMethodFamily.SHAPLEY,
        "Data Shapley: Equitable Valuation of Data for Machine Learning",
        "Amirata Ghorbani and James Zou",
        "ICML",
        2019,
        "https://proceedings.mlr.press/v97/ghorbani19c.html",
        None,
        "existing_native",
        _inputs(
            ("coalition_utility", "utility oracle for sampled prefixes"),
            ("permutations", "sample count or utility-call budget"),
            ("truncation_tolerance", "distance from grand-coalition utility"),
        ),
        "O(P * n * C_utility) worst case",
        "O(n + Pn statistics)",
        ("expensive retraining", "medium or large datasets", "approximate Data Shapley"),
        ("representative permutation samples", "documented truncation tolerance"),
        "Monte Carlo estimate of Shapley utility contribution",
        ("seed determinism", "utility-call budget", "convergence toward exact Shapley"),
        "contribution.shapley_tmc",
    ),
    ResearchMethodCard(
        "knn_shapley",
        "Exact kNN-Shapley",
        ResearchMethodFamily.SHAPLEY,
        "Towards Efficient Data Valuation Based on the Shapley Value",
        "Ruoxi Jia et al.",
        "AISTATS",
        2019,
        "https://proceedings.mlr.press/v89/jia19a.html",
        "https://pydvl.org/devel/value/knn-shapley/",
        "native",
        _inputs(
            ("validation_neighbors", "training units ranked by distance for each validation item"),
            ("labels", "training and validation labels"),
            ("k", "neighbor count of the evaluated kNN classifier"),
        ),
        "O(m * n log n) including neighbor sorting",
        "O(mn) for supplied neighbor tables",
        ("classification", "k-nearest-neighbor utility", "exact scalable Shapley"),
        ("distance ranking is fixed", "all valued units appear once per validation item"),
        "Exact kNN prediction-utility Shapley value averaged over validation items",
        ("published recursive formula", "validation averaging", "label symmetry"),
        "contribution.knn_shapley",
    ),
    ResearchMethodCard(
        "influence_functions",
        "Influence Functions",
        ResearchMethodFamily.INFLUENCE_FUNCTION,
        "Understanding Black-box Predictions via Influence Functions",
        "Pang Wei Koh and Percy Liang",
        "ICML",
        2017,
        "https://proceedings.mlr.press/v70/koh17a.html",
        "https://github.com/kohpangwei/influence-release",
        "native",
        _inputs(
            ("train_gradients", "per-unit training-loss gradients at fitted parameters"),
            ("inverse_hvp", "inverse-Hessian vector product for validation loss"),
            ("train_size", "normalizing training-set size"),
        ),
        "O(C_IHVP + n*d)",
        "O(n*d) inputs; O(d) working memory with precomputed IHVP",
        ("differentiable ERM", "debugging", "approximate deletion influence"),
        ("locally well-conditioned Hessian", "first-order upweighting approximation"),
        "First-order validation loss avoided by retaining each training unit",
        ("zero-gradient dummy", "gradient dimension", "inverse-Hessian identity case"),
        "contribution.influence_function",
    ),
    ResearchMethodCard(
        "tracin_cp",
        "TracInCP",
        ResearchMethodFamily.GRADIENT,
        "Estimating Training Data Influence by Tracing Gradient Descent",
        "Garima Pruthi, Frederick Liu, Satyen Kale, and Mukund Sundararajan",
        "NeurIPS",
        2020,
        "https://proceedings.neurips.cc/paper/2020/hash/e6385d39ec9394f2f3a354d9d2b88eec-Abstract.html",
        "https://github.com/google-research/google-research/tree/master/tracin",
        "native",
        _inputs(
            ("checkpoints", "saved model checkpoints and their learning rates"),
            ("train_gradients", "per-unit gradients at each checkpoint"),
            ("validation_gradient", "target or validation gradient at each checkpoint"),
        ),
        "O(n * C * d)",
        "O(n*d) streaming or O(n*C*d) materialized",
        ("SGD-trained differentiable models", "example influence", "harmful-point discovery"),
        ("checkpoint gradient dot products approximate loss change",),
        "Learning-rate-weighted gradient alignment summed across checkpoints",
        ("checkpoint additivity", "zero-gradient dummy", "harmful-sign preservation"),
        "contribution.tracin_cp",
    ),
    ResearchMethodCard(
        "leave_one_out_retraining",
        "Leave-One-Out Retraining",
        ResearchMethodFamily.DATA_DELETION,
        "Data Shapley: Equitable Valuation of Data for Machine Learning",
        "Amirata Ghorbani and James Zou",
        "ICML",
        2019,
        "https://proceedings.mlr.press/v97/ghorbani19c.html",
        None,
        "existing_native",
        _inputs(
            ("full_utility", "utility of the complete training set"),
            ("deleted_utilities", "utility after retraining without each unit"),
        ),
        "O(n * C_utility)",
        "O(n) results plus model-training memory",
        ("direct deletion auditing", "small to medium datasets", "retraining is feasible"),
        ("same learner and validation split for every deletion",),
        "Full-data utility minus utility after deleting one unit",
        ("full-minus-deleted identity", "dummy unit", "stable validation split"),
        "contribution.leave_one_out",
    ),
    ResearchMethodCard(
        "dataset_cartography",
        "Dataset Cartography",
        ResearchMethodFamily.TRAINING_DYNAMICS,
        "Dataset Cartography: Mapping and Diagnosing Datasets with Training Dynamics",
        "Swabha Swayamdipta et al.",
        "EMNLP",
        2020,
        "https://aclanthology.org/2020.emnlp-main.746/",
        "https://github.com/allenai/cartography",
        "native",
        _inputs(
            ("confidence_trajectories", "true-class probability for every unit and epoch"),
            ("correctness_trajectories", "correct-prediction indicator for every unit and epoch"),
        ),
        "O(n * T) after one training run",
        "O(n*T) inputs or O(n) online statistics",
        ("classification", "data diagnosis", "easy/ambiguous/hard example analysis"),
        ("same model and training run across units", "true-class probabilities are calibrated enough for comparison"),
        "Mean true-class confidence with variability and correctness components",
        ("epoch permutation invariance", "confidence bounds", "trajectory length agreement"),
        "contribution.dataset_cartography",
    ),
    ResearchMethodCard(
        "expected_value_sample_information",
        "Expected Value of Sample Information",
        ResearchMethodFamily.INFORMATION_VALUE,
        "Information Value Theory",
        "Ronald A. Howard",
        "IEEE Transactions on Systems Science and Cybernetics",
        1966,
        "https://doi.org/10.1109/TSSC.1966.300074",
        None,
        "native",
        _inputs(
            ("prior", "prior probability over decision-relevant states"),
            ("decision_utilities", "utility of each action in each state"),
            ("signal_likelihoods", "per-data-product likelihood of each signal outcome by state"),
        ),
        "O(n * |signals| * |actions| * |states|)",
        "O(|signals|*|states| + |actions|*|states|)",
        ("decision support", "data acquisition", "business-value valuation"),
        ("risk-neutral expected utility", "specified prior and likelihood model"),
        "Expected improvement in optimal decision utility after observing the data signal",
        ("non-negativity", "uninformative signal is zero", "likelihood normalization"),
        "contribution.expected_value_sample_information",
    ),
    ResearchMethodCard(
        "dvrl",
        "Data Valuation using Reinforcement Learning",
        ResearchMethodFamily.SURROGATE_MODEL,
        "Data Valuation using Reinforcement Learning",
        "Jinsung Yoon, Sercan Arik, and Tomas Pfister",
        "ICML",
        2020,
        "https://proceedings.mlr.press/v119/yoon20a.html",
        "https://github.com/google-research/google-research/tree/master/dvrl",
        "native_adapter",
        _inputs(
            ("selection_probabilities", "learned DVE probability for each training unit"),
            ("validation_reward", "target-task reward used to train the DVE"),
            ("model_ref", "reproducible reference to the trained DVE"),
        ),
        "DVRL training: O(E*n*(C_DVE+C_predictor)); adapter: O(n)",
        "DVRL model state plus O(n) imported probabilities",
        ("domain adaptation", "robust learning", "corrupted-sample discovery"),
        ("DVE was trained against the declared target-task reward",),
        "Learned probability that the DVE selects each unit for predictor training",
        ("unit identity preservation", "probability bounds", "model provenance present"),
        "contribution.dvrl",
    ),
)

_CARDS_BY_ID = {card.method_id: card for card in RESEARCH_METHOD_CARDS}
_CARDS_BY_COMPONENT = {card.component_name: card for card in RESEARCH_METHOD_CARDS}


def list_research_method_cards() -> tuple[ResearchMethodCard, ...]:
    return RESEARCH_METHOD_CARDS


def get_research_method_card(method_id: str) -> ResearchMethodCard:
    try:
        return _CARDS_BY_ID[method_id]
    except KeyError as exc:
        raise KeyError(f"unknown research valuation method: {method_id}") from exc


def get_research_method_card_for_component(component_name: str) -> ResearchMethodCard:
    try:
        return _CARDS_BY_COMPONENT[component_name]
    except KeyError as exc:
        raise KeyError(f"no research method card for component: {component_name}") from exc


def _ids(request: ContributionRequest) -> tuple[str, ...]:
    ids = tuple(unit.target_id for unit in request.units)
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("contribution unit IDs must be non-empty and unique")
    return ids


def _finite(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} must be a finite number") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} must be a finite number")
    return number


def _vector(value: Sequence[Any], label: str) -> tuple[float, ...]:
    result = tuple(_finite(item, label) for item in value)
    if not result:
        raise ValueError(f"{label} must not be empty")
    return result


def _dot(left: Sequence[float], right: Sequence[float], label: str) -> float:
    if len(left) != len(right):
        raise ValueError(f"{label} gradient dimension mismatch")
    return sum(a * b for a, b in zip(left, right, strict=True))


def _require_unit_mapping(
    values: Mapping[str, Any], ids: tuple[str, ...], label: str
) -> Mapping[str, Any]:
    missing = tuple(unit_id for unit_id in ids if unit_id not in values)
    if missing:
        raise ValueError(f"{label} is missing units: {', '.join(missing)}")
    return values


class KNNShapleyValuator(ContributionValuator):
    """Exact recursive kNN-Shapley from Jia et al. (AISTATS 2019)."""

    research_card = _CARDS_BY_ID["knn_shapley"]

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "contribution.knn_shapley",
            "1.0.0",
            "data_value",
            "contribution_valuator",
            capabilities=("shapley", "knn", "exact", "paper_source"),
        )

    def value_contributions(
        self,
        request: ContributionRequest,
        utility: UtilityFunction,
        context: RunContext,
    ) -> ContributionReport:
        del utility
        ids = _ids(request)
        k = int(request.method_options.get("k", 1))
        if k <= 0:
            raise ValueError("k must be positive")
        validation = tuple(request.method_options.get("validation_neighbors", ()))
        if not validation:
            raise ValueError("validation_neighbors must not be empty")
        totals = dict.fromkeys(ids, 0.0)
        for validation_index, item in enumerate(validation):
            validation_label = item.get("label")
            neighbors = sorted(
                item.get("neighbors", ()),
                key=lambda row: _finite(row.get("distance"), "neighbor distance"),
            )
            neighbor_ids = tuple(str(row.get("target_id")) for row in neighbors)
            if len(neighbor_ids) != len(ids) or set(neighbor_ids) != set(ids):
                raise ValueError("each validation neighbor table must contain every valued unit once")
            matches = [1.0 if row.get("label") == validation_label else 0.0 for row in neighbors]
            values = [0.0] * len(ids)
            values[-1] = matches[-1] / len(ids)
            for position in range(len(ids) - 2, -1, -1):
                rank = position + 1
                coefficient = min(k, rank) / (k * rank)
                values[position] = values[position + 1] + (
                    matches[position] - matches[position + 1]
                ) * coefficient
            for unit_id, value in zip(neighbor_ids, values, strict=True):
                totals[unit_id] += value
        estimates = tuple(
            ValueEstimate(
                unit_id,
                totals[unit_id] / len(validation),
                "utility",
                diagnostics={"validation_items": len(validation), "k": k},
            )
            for unit_id in ids
        )
        return ContributionReport(
            request.product.product_id,
            "knn_shapley",
            estimates,
            utility_calls=0,
            converged=True,
            diagnostics={
                "run_id": context.run_id,
                "research_method_id": "knn_shapley",
                "validation_items": len(validation),
                "k": k,
            },
        )


class InfluenceFunctionValuator(ContributionValuator):
    """First-order deletion influence using a supplied inverse-Hessian vector product."""

    research_card = _CARDS_BY_ID["influence_functions"]

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "contribution.influence_function",
            "1.0.0",
            "data_value",
            "contribution_valuator",
            capabilities=("influence", "gradient", "hessian", "paper_source"),
        )

    def value_contributions(self, request, utility, context):
        del utility
        ids = _ids(request)
        gradients = _require_unit_mapping(
            request.method_options.get("train_gradients", {}), ids, "train_gradients"
        )
        input_mode = "inverse_hvp"
        if "inverse_hvp" in request.method_options:
            inverse_hvp = _vector(request.method_options["inverse_hvp"], "inverse_hvp")
        else:
            input_mode = "inverse_hessian"
            validation = _vector(
                request.method_options.get("validation_gradient", ()), "validation_gradient"
            )
            matrix = tuple(request.method_options.get("inverse_hessian", ()))
            if len(matrix) != len(validation):
                raise ValueError("inverse_hessian dimension mismatch")
            rows = tuple(_vector(row, "inverse_hessian row") for row in matrix)
            if any(len(row) != len(validation) for row in rows):
                raise ValueError("inverse_hessian dimension mismatch")
            inverse_hvp = tuple(_dot(row, validation, "inverse_hessian") for row in rows)
        train_size = int(request.method_options.get("train_size", len(ids)))
        if train_size <= 0:
            raise ValueError("train_size must be positive")
        estimates = []
        for unit_id in ids:
            gradient = _vector(gradients[unit_id], f"train_gradients[{unit_id}]")
            value = _dot(gradient, inverse_hvp, unit_id) / train_size
            estimates.append(
                ValueEstimate(
                    unit_id,
                    value,
                    "validation_loss_avoided",
                    diagnostics={"train_size": train_size},
                )
            )
        return ContributionReport(
            request.product.product_id,
            "influence_function",
            tuple(estimates),
            converged=True,
            diagnostics={
                "run_id": context.run_id,
                "research_method_id": "influence_functions",
                "input_mode": input_mode,
                "train_size": train_size,
            },
        )


class TracInValuator(ContributionValuator):
    """TracInCP checkpoint-gradient dot-product estimator."""

    research_card = _CARDS_BY_ID["tracin_cp"]

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "contribution.tracin_cp",
            "1.0.0",
            "data_value",
            "contribution_valuator",
            capabilities=("gradient", "checkpoint", "influence", "paper_source"),
        )

    def value_contributions(self, request, utility, context):
        del utility
        ids = _ids(request)
        checkpoints = tuple(request.method_options.get("checkpoints", ()))
        if not checkpoints:
            raise ValueError("checkpoints must not be empty")
        totals = dict.fromkeys(ids, 0.0)
        components = {unit_id: {} for unit_id in ids}
        for index, checkpoint in enumerate(checkpoints):
            checkpoint_id = str(checkpoint.get("checkpoint_id", index))
            learning_rate = _finite(checkpoint.get("learning_rate"), "learning_rate")
            validation = _vector(
                checkpoint.get("validation_gradient", ()), "validation_gradient"
            )
            gradients = _require_unit_mapping(
                checkpoint.get("train_gradients", {}), ids, "train_gradients"
            )
            for unit_id in ids:
                gradient = _vector(gradients[unit_id], f"train_gradients[{unit_id}]")
                contribution = learning_rate * _dot(gradient, validation, unit_id)
                totals[unit_id] += contribution
                components[unit_id][checkpoint_id] = contribution
        estimates = tuple(
            ValueEstimate(
                unit_id,
                totals[unit_id],
                "gradient_influence",
                components=components[unit_id],
                diagnostics={"checkpoints": len(checkpoints)},
            )
            for unit_id in ids
        )
        return ContributionReport(
            request.product.product_id,
            "tracin_cp",
            estimates,
            converged=True,
            diagnostics={
                "run_id": context.run_id,
                "research_method_id": "tracin_cp",
                "checkpoints": len(checkpoints),
            },
        )


class DatasetCartographyValuator(ContributionValuator):
    """Expose the confidence, variability, and correctness coordinates of Data Maps."""

    research_card = _CARDS_BY_ID["dataset_cartography"]

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "contribution.dataset_cartography",
            "1.0.0",
            "data_value",
            "contribution_valuator",
            capabilities=("training_dynamics", "confidence", "paper_source"),
        )

    def value_contributions(self, request, utility, context):
        del utility
        ids = _ids(request)
        confidence = _require_unit_mapping(
            request.method_options.get("confidence_trajectories", {}),
            ids,
            "confidence_trajectories",
        )
        correctness = _require_unit_mapping(
            request.method_options.get("correctness_trajectories", {}),
            ids,
            "correctness_trajectories",
        )
        estimates = []
        epochs = set()
        for unit_id in ids:
            trajectory = _vector(confidence[unit_id], f"confidence_trajectories[{unit_id}]")
            if any(value < 0 or value > 1 for value in trajectory):
                raise ValueError("confidence values must be between 0 and 1")
            correct = _vector(correctness[unit_id], f"correctness_trajectories[{unit_id}]")
            if len(correct) != len(trajectory):
                raise ValueError("confidence and correctness trajectories must have equal length")
            if any(value not in {0.0, 1.0} for value in correct):
                raise ValueError("correctness values must be 0 or 1")
            epochs.add(len(trajectory))
            mean = sum(trajectory) / len(trajectory)
            variability = math.sqrt(
                sum((value - mean) ** 2 for value in trajectory) / len(trajectory)
            )
            correctness_rate = sum(correct) / len(correct)
            estimates.append(
                ValueEstimate(
                    unit_id,
                    mean,
                    "mean_true_class_confidence",
                    components={
                        "confidence": mean,
                        "variability": variability,
                        "correctness": correctness_rate,
                    },
                    diagnostics={"epochs": len(trajectory)},
                )
            )
        return ContributionReport(
            request.product.product_id,
            "dataset_cartography",
            tuple(estimates),
            converged=True,
            diagnostics={
                "run_id": context.run_id,
                "research_method_id": "dataset_cartography",
                "epoch_counts": tuple(sorted(epochs)),
            },
        )


class ExpectedValueOfInformationValuator(ContributionValuator):
    """Expected value of sample information under a finite Bayesian decision model."""

    research_card = _CARDS_BY_ID["expected_value_sample_information"]

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "contribution.expected_value_sample_information",
            "1.0.0",
            "data_value",
            "contribution_valuator",
            capabilities=("information_value", "decision_utility", "bayesian", "paper_source"),
        )

    def value_contributions(self, request, utility, context):
        del utility
        ids = _ids(request)
        prior = {
            str(state): _finite(probability, f"prior[{state}]")
            for state, probability in request.method_options.get("prior", {}).items()
        }
        if not prior or any(value < 0 for value in prior.values()):
            raise ValueError("prior must contain non-negative state probabilities")
        if not math.isclose(sum(prior.values()), 1.0, rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError("prior probabilities must sum to 1")
        raw_utilities = request.method_options.get("decision_utilities", {})
        if not raw_utilities:
            raise ValueError("decision_utilities must not be empty")
        action_utilities = {}
        for action, state_values in raw_utilities.items():
            if set(state_values) != set(prior):
                raise ValueError("every decision action must specify every state")
            action_utilities[str(action)] = {
                state: _finite(state_values[state], f"decision utility {action}/{state}")
                for state in prior
            }
        baseline = max(
            sum(prior[state] * values[state] for state in prior)
            for values in action_utilities.values()
        )
        signal_models = _require_unit_mapping(
            request.method_options.get("signal_likelihoods", {}), ids, "signal_likelihoods"
        )
        estimates = []
        for unit_id in ids:
            outcomes = signal_models[unit_id]
            if not outcomes:
                raise ValueError("signal likelihood model must contain outcomes")
            normalized_outcomes = {}
            for outcome, state_likelihoods in outcomes.items():
                if set(state_likelihoods) != set(prior):
                    raise ValueError("every signal outcome must specify every state")
                normalized_outcomes[str(outcome)] = {
                    state: _finite(
                        state_likelihoods[state], f"signal likelihood {unit_id}/{outcome}/{state}"
                    )
                    for state in prior
                }
            for state in prior:
                total = sum(values[state] for values in normalized_outcomes.values())
                if not math.isclose(total, 1.0, rel_tol=1e-9, abs_tol=1e-9):
                    raise ValueError("signal outcome likelihoods must sum to 1 for each state")
                if any(values[state] < 0 for values in normalized_outcomes.values()):
                    raise ValueError("signal likelihoods must be non-negative")
            informed = 0.0
            for likelihoods in normalized_outcomes.values():
                informed += max(
                    sum(
                        prior[state] * likelihoods[state] * utilities[state]
                        for state in prior
                    )
                    for utilities in action_utilities.values()
                )
            evsi = max(0.0, informed - baseline)
            estimates.append(
                ValueEstimate(
                    unit_id,
                    evsi,
                    "decision_utility",
                    components={
                        "expected_utility_with_information": informed,
                        "baseline_expected_utility": baseline,
                    },
                    diagnostics={"outcomes": len(normalized_outcomes)},
                )
            )
        return ContributionReport(
            request.product.product_id,
            "expected_value_sample_information",
            tuple(estimates),
            converged=True,
            diagnostics={
                "run_id": context.run_id,
                "research_method_id": "expected_value_sample_information",
                "baseline_expected_utility": baseline,
                "states": len(prior),
                "actions": len(action_utilities),
            },
        )


class DVRLValueAdapter(ContributionValuator):
    """Import the learned selection probabilities emitted by a trained DVRL DVE."""

    research_card = _CARDS_BY_ID["dvrl"]

    @property
    def spec(self) -> ComponentSpec:
        return ComponentSpec(
            "contribution.dvrl",
            "1.0.0",
            "data_value",
            "contribution_valuator",
            capabilities=("reinforcement_learning", "surrogate", "paper_source"),
        )

    def value_contributions(self, request, utility, context):
        del utility
        ids = _ids(request)
        probabilities = _require_unit_mapping(
            request.method_options.get("selection_probabilities", {}),
            ids,
            "selection_probabilities",
        )
        estimates = []
        for unit_id in ids:
            probability = _finite(probabilities[unit_id], f"selection_probabilities[{unit_id}]")
            if not 0 <= probability <= 1:
                raise ValueError("DVRL selection probabilities must be between 0 and 1")
            estimates.append(
                ValueEstimate(
                    unit_id,
                    probability,
                    "selection_probability",
                    diagnostics={"model_ref": request.method_options.get("model_ref")},
                )
            )
        model_ref = str(request.method_options.get("model_ref", "")).strip()
        if not model_ref:
            raise ValueError("DVRL adapter requires model_ref provenance")
        if "validation_reward" not in request.method_options:
            raise ValueError("DVRL adapter requires validation_reward")
        validation_reward = _finite(
            request.method_options["validation_reward"], "validation_reward"
        )
        return ContributionReport(
            request.product.product_id,
            "dvrl",
            tuple(estimates),
            converged=True,
            diagnostics={
                "run_id": context.run_id,
                "research_method_id": "dvrl",
                "model_ref": model_ref,
                "validation_reward": validation_reward,
                "adapter_scope": "trained_dve_outputs",
            },
        )


__all__ = [
    "DVRLValueAdapter",
    "DatasetCartographyValuator",
    "ExpectedValueOfInformationValuator",
    "InfluenceFunctionValuator",
    "KNNShapleyValuator",
    "MethodInputRequirement",
    "RESEARCH_METHOD_CARDS",
    "ResearchMethodCard",
    "ResearchMethodFamily",
    "TracInValuator",
    "get_research_method_card",
    "get_research_method_card_for_component",
    "list_research_method_cards",
]
