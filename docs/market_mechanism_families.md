# Market mechanism families

DataValor exposes heterogeneous market mechanisms through one execution and
reporting contract. `MarketMechanismSuite` retains the economic assumptions of
each mechanism while returning the same configuration, payment, welfare,
revenue, fairness, and computational-cost fields.

## Covered families

`default_market_mechanism_suite()` provides one executable representative for
each family:

| Family | Default mechanism | Main configuration and behavior | Declared complexity |
|---|---|---|---|
| Posted price | `PostedPriceMechanism` | seller posts a take-it-or-leave-it price | `O(b log b)` |
| Single-sided auction | `SecondPriceAuction` | highest bid wins and pays the next bid | `O(b log b)` |
| Double market | `McAfeeDoubleAuction` | trade reduction or a feasible candidate clearing price | `O((b+s) log(b+s))` |
| Budget procurement | `BudgetAwareProcurement` | cost-ranked procurement with a declared buyer budget | `O(s log s)` |
| Combinatorial procurement | `CombinatorialProcurementMechanism` | value-maximizing, non-overlapping bundles under budget; deterministic greedy fallback above the exact limit | `O(2^s)` exact, `O(s log s)` fallback |
| Multi-attribute matching | `MultiAttributeMatchingMechanism` | hard constraints followed by price, quality, freshness, reputation, and rights-fit scoring; midpoint settlement | `O(b*s*p + m log m)` |
| Bargaining | `AlternatingOffersBargainingMechanism` | finite-round buyer and seller concession schedules with a complete offer trace | `O(b*s + r)` |
| Revenue sharing | `ContributionRevenueSharingMechanism` | non-negative contribution weights with cent-level reconciliation | `O(s log s)` |
| Dynamic mechanism | `DynamicPostedPriceMechanism` | sequential posted-price updates from observed acceptance | `O(b+s)` per round |

Here `b`, `s`, `p`, `m`, and `r` denote bids, asks, products, feasible match
candidates, and bargaining rounds. These are algorithmic declarations. Each
run also records measured wall-clock time and deterministic work units.

The suite reuses the existing mature mechanisms for posted price, auctions,
double markets, and budget procurement. The remaining five mechanisms are
implemented in `mechanism_families.py` because matching-only helpers or class
names without settlement behavior are not sufficient for an executable market
run.

## Unified output

Every `MechanismRunReport` contains:

- `configuration`: stable mechanism ID, component, family, constructor
  parameters, request-specific runtime parameters, assumptions, and declared
  complexity;
- `payments`: the exact typed `Payment` records from the outcome;
- `welfare`: mechanism-reported welfare plus reconstructed buyer value and
  seller cost when allocations contain enough evidence;
- `revenue`: buyer payments, seller receipts, and platform net revenue grouped
  by currency;
- `fairness`: participant coverage, Jain indices for buyer allocation and
  seller revenue, seller-revenue Gini, individual rationality, and budget
  feasibility where they are observable;
- `computational_cost`: declared complexity, elapsed time, work units, and the
  number of bids, asks, and products.

Revenue is computed from the payment graph rather than by summing every
transfer. In particular, a payment into the platform and a corresponding
payment out to a seller are recorded as platform inflow and outflow, not as two
independent sales.

Fairness values are descriptive outcome statistics. They do not imply that a
mechanism satisfies a formal fairness axiom. Individual rationality and budget
feasibility are reported only when the submitted bids or budgets make those
properties observable.

## Run the default suite

```python
from datavalor.core import RunContext
from datavalor.data_price import default_market_mechanism_suite

suite = default_market_mechanism_suite()

for mechanism_id in suite.names():
    report = suite.run(mechanism_id, pricing_request, RunContext(mechanism_id))
    print(
        report.configuration.family.value,
        report.welfare.social_welfare,
        report.revenue.seller_revenue_by_currency,
        report.fairness.seller_revenue_jain,
        report.computational_cost.elapsed_seconds,
    )
```

The same `PricingRequest` can be used when its bids, asks, and market context
satisfy each mechanism's stated assumptions. For controlled comparisons it is
usually preferable to construct one request per family and keep the underlying
participants, valuations, reserves, and products aligned.

## Family-specific inputs

### Combinatorial procurement

Provide:

```python
market_context={
    "budget": 1000,
    "buyer_id": "buyer",
    "ask_values": {"ask-a": 600, "ask-bundle": 1400},
}
```

An ask may cover more than one product. By default, winning asks cannot overlap
on a product. Set `allow_product_overlap=True` only when duplicate procurement
is intentional. Up to `max_exact_asks`, winner determination enumerates
feasible subsets; above that threshold it switches to a deterministic
value-per-cost heuristic and identifies the mode in diagnostics.

### Multi-attribute matching

Product or ask metadata may supply `quality`, `freshness`, `reputation`, and
`rights_fit` on `[0, 1]`. A bid may impose `min_quality`, `min_freshness`,
`min_reputation`, and `min_rights_fit`. Feasible candidates are scored with
`attribute_weights` from the market context, and winning pairs settle at the
midpoint between bid and reserve.

### Bargaining

Configure `maximum_rounds`, `buyer_concession_rate`, and
`seller_concession_rate` in the mechanism constructor. Each round records both
offers. A trade occurs when the offers cross; otherwise the result explicitly
reports `agreement=False` and no payment.

### Revenue sharing

Provide `total_revenue` and a `contributions` mapping keyed by seller ID.
Negative weights are clipped to zero, all-zero weights fall back to equal
shares, and the final recipient receives the rounding residual so payments
reconcile exactly.

### Dynamic posted price

The mechanism uses the current posted price for the present round and then
updates the next price according to the observed acceptance signal, learning
rate, and target acceptance. The instance retains its round and price state, so
one instance should represent one market trajectory.

## Add another mechanism

Any `PricingMechanism` can enter the common comparison without changing the
report schema:

```python
suite.register(
    "my_mechanism",
    mechanism,
    MechanismFamily.DYNAMIC,
    parameters={"learning_rate": 0.05},
    assumptions=("sequential feedback",),
    complexity="O(n log n)",
)
```

`PRICING_MECHANISMS` also registers the five newly implemented mechanism
classes with their default constructors for the existing component-discovery
path.
