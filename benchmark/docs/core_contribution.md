# DataMechBench 核心贡献

本文档固定项目的主叙事。README、生成报告和后续论文应从这里派生，而不是分别增加新的 novelty。

## 唯一中心命题

> DataMechBench evaluates data-market methods as complete mechanisms and
> admits a comparison only when the required outcome capabilities,
> evaluator-held evidence, and economic constraints are jointly observable.

现有研究常分别报告数据价值分数、采购效用或交易福利。这样容易把没有 payment 的
方法当作完整市场机制，把缺失真值当成性质通过，或把不同决策问题的数字压成总分。
DataMechBench 的比较单元是：

\[
(M,S,K,E),\quad
M=(s,x,p,\Theta,\mathcal C,\Pi),
\]

其中 (M) 是机制 profile，(S) 是 setting，(K) 是指标，(E) 是 evaluator
实际掌握的证据。只有所需能力和证据同时存在，(M) 才能进入 ((S,K)) 的比较。

## 三项核心技术贡献

### C1. 完整机制 profile

Runner 先保存 score、allocation、payment 和诊断，再由 evaluator 计算指标。方法的
类型空间、约束、论文来源、实现角色和已知偏差与结果一起保存。缺失输出不会在报告层
被修补成零。

### C2. 合取式比较资格

对指标 (K) 定义所需能力 (R_C(K)) 和证据 (R_E(K))。方法 (M) 在 setting
(S) 上的资格为：

\[
Q(M,S,K)=
\mathbf 1[R_C(K)\subseteq C(M)]
\mathbf 1[R_E(K)\subseteq E(S)].
\]

这是可审计的偏序/合取规则，不是人工加权质量分。它使 raw performance、支付约束、
有限策略证据和来源保真度能够并列展示，又不把它们混成一个分数。

### C3. 结构响应驱动的机制选择

平均榜单之外，benchmark 沿三个具有机制意义的轴组织比较：owner replication、
seller concentration/budget pressure、market thickness/bid-ask geometry。目标是识别
什么时候机制排序、约束资格或候选集合发生变化，而不是宣布一个跨市场永久冠军。

## 范畴完整性

三个任务覆盖一条数据市场决策链中的不同机制问题：

1. 数据贡献估值：从数据效用到 owner-level attribution；
2. 预算约束数据采购：从 seller cost、buyer utility 和预算到 allocation/payment；
3. 双边数据交易：从 buyer/seller reports 到 matching、transfer 和 gain from trade。

每个任务按适用性报告八个维度：decision performance、economic constraints、
strategic evidence、privacy evidence、security robustness、structural response、
resource use 和 provenance。privacy/security 主榜采用论文主张与 threat model 准入，
一般机制的有限域攻击结果只作为 diagnostics；各子榜不与任务性能合成总分，三个任务
也不合成总排名。

Reference tier 固定 6/6/5 个方法，承担快速执行和版本验证；Extended tier 包含
17/14/13 个方法，承担宽横向比较。论文机制、官方 adapter、机制变体、常见 baseline
和 oracle 分角色报告，不因共同出现在一张表中就被视为同等研究贡献。

## Supporting validation，不是额外 novelty

以下构件用于证明三项核心贡献确实被实现，但不单独作为第四、第五项贡献：

- outcome schema 和 trusted evaluator；
- golden/parity case 与来源/实现偏差记录；
- finite-report strategic audit；
- source-block statistics 和 held-out case bank；
- track-native scaling counters；
- ID、顺序和货币单位的 metamorphic checks；
- deterministic manifest、submission validator 和 release gate。

验证强度遵循典型 benchmark 的合理标准：足以发现接口漂移、缺失输出和明显错误，
但不把工程审计规模本身当成研究立意。

## 系统评估的用途

DataMechBench 支持三个具体动作：

- **筛选：**在共同 setting 中找出性能可用且必要约束可审计的候选机制；
- **诊断：**区分性能差、支付失败、证据缺失、假设迁移和结构敏感性；
- **扩展：**用同一 outcome 和资格合同接入新机制、新 case 与新指标。

因此它既服务于机制论文的公平比较，也服务于数据采购和交易系统的部署前评估；
它不提供自动合规认证、真实私有类型恢复或无人监督的市场部署许可。

## 统一口径与新的决策证据

研究对象、评估主体和逐任务指标单位以 `benchmark_definition.yaml` 与
[`benchmark_research_guide.md`](benchmark_research_guide.md) 为准。`utility_recovery`
是 owner deletion effects 的 Spearman 相关，实际测试效用另报。

新的 `direct_market_decisions_v1` 用 14 个采购方法解释价格—效用对应关系和约束筛选
怎样改变推荐。它属于探索性 matched study；五个平台折叠、同平台价格模式和机制种子
不作为独立市场实验。其作用是把“应该补采什么经济信息”和“推荐能否迁移”变成可测问题。
