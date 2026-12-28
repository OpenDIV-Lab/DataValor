# Evaluation protocol

## Parameter selection and evaluation budget

`catalog/evaluation_budget.yaml` is the executable fairness contract for all
public reference and extended comparisons. Reference methods use frozen paper
or implementation defaults with no selection trials. Extended methods may use
at most 20 development-only trials per method-setting pair; held-out outcomes
are unavailable to parameter selection in both suites. Every run uses the
declared fixed seed set, must disclose external training data, and reports
runtime, peak memory, and a track-native operation count. The checker rejects
method-count drift, held-out tuning, incomplete seed policies, and missing
resource fields before results can enter a release.

`catalog/evaluation_ledger.yaml` binds that policy to the actual public configs,
selection-data declaration, observed trial count, held-out access declaration,
external-data declaration, method set, and seeds. Release construction validates
the ledger. The compact reference config is explicitly labelled
`smoke_verification`; only the three-seed extended-evidence config is currently
labelled `paper_comparison`, so a successful reference smoke run is not presented
as paper-scale evaluation evidence.

This budget makes selection opportunity comparable. It does not make wall-clock
measurements hardware independent, and resource measurements therefore remain
separate from decision-quality and economic-constraint metrics.

## Scaling tiers

`catalog/scaling_ladder.yaml` separates three claims. The **exact** tier runs
every headline mechanism at small sizes where complete comparison is feasible.
The **research** tier evaluates declared scalable research implementations at
intermediate sizes. The **practical** tier is an operational stress test for the
most scalable registered implementations. Each row reports runtime, Python peak
memory, and track-native work counters; no cross-track resource score is formed.
Intermediate and practical cases are deterministic synthetic stress cases and
must not be described as observed market evidence.

## Privacy/security comparison density

Privacy-first and security-first panels are local to one protected object,
threat model, setting, and metric contract. A panel needs at least two fully
executable primary mechanisms with complete configured-case coverage before it
can emit ranks or a Pareto-frontier claim. A one-method panel remains visible as
`evidence_only_sparse_panel`: its measurements are useful implementation
evidence, but they are not a comparative leaderboard. The generated
`privacy_security_panel_coverage.csv` distinguishes missing settings, sparse
catalog coverage, incomplete observed coverage, and mature comparative panels.

DataMechBench 先记录机制 outcome，再由可信 evaluator 复算指标。估值方法返回完整
owner score vector；采购和交易方法返回 allocation，并在声明相应能力时返回 payment。
报告层不得补造机制没有产生的输出。

## Comparison eligibility

对方法 (M)、setting (S) 和指标 (K)，定义：

- (C(M))：方法声明并由 outcome schema 验证的 capabilities；
- (E(S))：该 setting 中 evaluator 实际掌握的 evidence；
- (R_C(K))、(R_E(K))：计算和解释指标所需的能力与证据。

只有当

\[
R_C(K)\subseteq C(M)\quad\text{and}\quad R_E(K)\subseteq E(S)
\]

时，结果才进入该指标的 leaderboard。否则返回 `ineligible` 并列出
`missing_capabilities` 和 `missing_evidence`。这一规则是合取资格，不是加权得分。

例如，efficient allocation 可以进入 gain-from-trade 比较，但没有 payment 时不能
进入 WBB 或 participant-IR 比较；没有 evaluator-held costs/values 时也不能把这些
约束标为通过。

## Aggregation and ranking

- 只在同一 track、setting、metric 和兼容 case 上比较；
- seed 先在 case 内聚合，独立 source block 才是确认性推断单位；
- performance rank 与 constraint-qualified rank 分开保存；
- coverage 不完整的方法不以缺失值参与有利排名；
- method、baseline 和 oracle 角色显式展示；
- 不定义跨轨道 composite score。

## Evidence levels

Development、held-out、independent source、controlled diagnostic 和
theory-boundary evidence 分开记录。Reference run 验证安装、接口和 evaluator 合同；
它不替代论文级 evidence release。有限报告域无 profitable deviation 只说明在该域中
未找到反例，不提升为 DSIC/BIC theorem。

## Structural evaluation

三个主结构族分别为 owner replication、seller concentration/budget pressure 和
market thickness/bid-ask geometry。报告响应曲线、constraint activation 和排序变化，
不以一个泛化“robustness”分数替代具体机制现象。

## Privacy-first and security-first mechanism boards

主榜准入由 `privacy_security_mechanisms.yaml` 决定。只有 cited work 把隐私或安全作为
机制的中心问题，且 benchmark 能声明 protected object、threat model、paper-aligned
setting、metric 和 implementation fidelity 时，方法才是 `primary_method`。普通方法
只有在相关论文确实将其作为基线时才能作为 `comparator`，并且没有主榜 rank。

隐私榜包含 fixed-DP valuation release 与 privacy-type procurement：前者同时展示任务效用
和正式 privacy budget，后者在独立、正相关和负相关成本类型下执行 fixed-budget 与 fixed-
accuracy contract。安全榜包含 noisy-utility、replication 和 stochastic deletion risk；
分别检查 clean-rank recovery、reward-share gain 与 expected/tail post-deletion value。
不同 threat model 不做总分。

Secure appraisal、distribution shift 和 hierarchical overvaluation 等相关工作在缺少
原论文协议时标记为 `catalogued_requires_setting`。它们
显示在 coverage 表而不是排名表中。原有 finite-grid transcript leakage、unilateral
deviation、IR/budget/WBB failure 和 false-trade 测试继续作为一般机制诊断；这些诊断既
不是 differential privacy，也不会把被测普通机制自动变成隐私/安全方法。

研究池当前至少包含 10 个 privacy-first 和 10 个 security-first 方法对象。该门槛约束
相关文献覆盖，不允许用普通方法填数。`executable_primary` 表示 paper-setting、正式保证
与主张指标均已实现；`executable_algorithmic_core` 表示算法核心可运行但论文协议仍有
缺口，后者不参与排名。文献覆盖不允许用普通方法填数；实际排名还要求同一子面板至少
两个完整主方法都覆盖全部配置用例，单方法面板仅作为 evidence-only 结果。

可执行面板先在 case 内聚合 seed，再对 case 宏平均。Coverage 的分母是配置实际要求的
`(case_id, seed)` 单元，并按方法的 deterministic/stochastic 声明生成；只有所有必需单元完整的
`executable_primary` 行参与排名；N/A 保留原因。privacy、security 与 decision
performance 分榜报告，不产生跨榜 composite score。

每个可执行 panel 还声明多轴 frontier 和 hard constraints。case matrix 保留 protected
object、threat model、regime 与 independent block；Pareto 资格要求完整 case coverage、
全部轴可测且预算等硬约束通过。`privacy_security_findings` 使用预先定义的成对对比量化
matched private valuation、cost/data correlation、deletion tail risk、utility noise 与
replication transfer。采购面板另用机制专属的 privacy-cost IR、有限误报收益和 allocation
monotonicity 检查；有限报告网格无反例只构成实证 guardrail，不表述为 truthfulness 证明。

## Resource and representation checks

资源以轨道原生向量报告：valuation utility calls、procurement utility-oracle calls、
trading reports/clearing passes。有限 scaling ladder 用于检查实现随规模变化的基本行为，
不拟合未经支持的渐近复杂度。

Reference outcome 还检查 participant-ID、mapping order 和货币单位 round trip。这些
metamorphic checks 验证持久化表示，不证明机制理论正确性。

## Versioning

`catalog/benchmark_definition.yaml` 是任务、套件和资格的事实源；生成的
`reproduction/benchmark_overview.{json,md}` 必须与其一致。Task/case/metric contract
发生语义变化时提升 benchmark 版本；新增 open-division 方法不重写冻结历史结果。

## 2026-12-23：指标与确认性决策口径

- `utility_recovery` 使用 evaluator-held owner deletion effects 计算 Spearman 相关，
  值域 [-1,1]；它不是效用比例。实际测试效用、增量 oracle-gain ratio 与原始 oracle
  ratio 各保留其单位和分母，不因数值接近就混合。
- `analyze_confirmatory_contrasts` 的新研究默认规则为 `interval_and_holm`：区间方向与
  Holm 校正检验均支持时才保留 confirmed/discrepant，默认 alpha=0.05。协议先声明
  multiplicity family 和统计单位；不得事后为取得显著性换规则。
- 已冻结 v1/v2 的回放入口显式使用 `legacy_interval`。旧 confirmed 标签没有使用调整
  后 p 值；其唯一 v1 示例 adjusted p=0.5，只是有限区块方向/区间结果。旧数据不重标。
- `direct_market_decisions_v1` 是单独规定的探索性 matched study。成本分配、预算和
  选择政策为实验因素；平台为来源层级，多个 mode、数据集交叉单元和种子不当作新增
  独立真实市场。报告保留精确平局和 0.01 容差候选集合。
- 训练侧通过约束不等于目标侧通过。跨平台评价同时报告失败数及分母、在共同通过
  case 上的效用差、只在可比较 case 上定义的 regret，不能把不同缺失分母的均值
  当作同一性能比较。
