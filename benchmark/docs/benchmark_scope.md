# DataMechBench 范畴与 benchmark 组成

DataMechBench 参考成熟 benchmark 的组成方式：明确任务、固定输入输出、代表性 case、
强初始方法集、统一 evaluator、诊断切片、版本化结果和扩展接口。参考对象不必与数据
市场内容相同；借鉴的是 benchmark 的必要构件，而不是复制其研究任务。

## 任务范围

### 1. 数据贡献估值

输入是 owner partition、固定下游任务和 coalition utility；输出是每个 owner 的
有限价值分数。主要 setting 覆盖真实 owner-level ML utility、可控污染和数据复制。
主要指标包括 owner-deletion effect 的 Spearman 排名相关、reference rank agreement 和 corruption detection；
其中历史指标 ID `utility_recovery` 指相关系数（[-1, 1]），并非恢复了多少比例的效用；
实际下游效用另用 `topk_test_utility` 和 `addition_auc` 表示。
replication reward gain 与 utility-call cost 作为结构与资源诊断。

该任务回答“谁的数据对当前任务有用”，不把 value score 自动解释为支付或因果贡献。

### 2. 预算约束数据采购

输入是 seller reports、buyer utility 和硬预算；输出是 seller allocation，并在机制
声明支付能力时输出 payment。setting 覆盖 additive、submodular、measured ML utility、
seller concentration 和 budget pressure。主要指标为 oracle-relative buyer utility；
预算违反、seller IR 和有限报告域 deviation 是独立 guardrail。

该任务比较预算可行采购机制。原论文的单调、次模或大市场假设不会因在 ML utility
上运行而自动转移。

### 3. 双边数据交易

输入是 buyer bids、seller asks 及 evaluator-held values/costs；输出是 matching 和
transfer。当前主范围为 homogeneous single-unit double auction，setting 覆盖不同
供需重叠、相关类型、无交易安全例和市场厚度。主要指标为 gain-from-trade ratio 与
trade-count loss；IR、WBB/SBB、false trade 和 finite deviation 分开报告。

该任务回答“多少有效交易可以在制度约束下实现”，不把合成或校准类型称为真实私有
保留价。

## 八个评估维度

1. **决策性能：**估值决策效用、采购 buyer utility、交易 gain from trade；
2. **经济约束：**budget、payment completeness、IR、WBB/SBB；
3. **策略证据：**复制收益及声明有限域中的 profitable deviation witness；
4. **隐私证据：**隐私优先机制的正式预算/协议与保留的估值或市场效用；
5. **安全稳健性：**安全优先机制在其论文声明的噪声或攻击模型中的稳健性；
6. **结构响应：**复制、集中度、预算压力、厚度与 bid-ask geometry；
7. **资源使用：**utility calls、oracle calls、reports、clearing passes；
8. **来源与实现保真度：**论文/repo、算法位置、版本、角色和已知偏差。

这些维度互不替代。性能高不代表约束通过，运行时间短不覆盖 payment 缺失，有限域
无反例也不构成一般策略真实性证明。普通机制的 transcript 泄露与有限攻击诊断独立
保留，但不作为隐私/安全主榜的论文准入依据。

## 两级方法套件

| 轨道 | Reference | Extended | 作用 |
|---|---:|---:|---|
| Valuation | 6 | 17 | Shapley/Banzhaf/volume 主线，加上 privacy-first valuation、least-core、sampling 与 gradient methods |
| Procurement | 6 | 14 | proportional-share、CGL、Jalaly--Tardos 主线，加上 BFM-VM、TripleEagle、VCG/posted offer |
| Trading | 5 | 13 | McAfee/SBBA/MUDA 主线，加上 efficient/VCG、pay-as-bid、k-double 与 random sampling |

Reference tier 是稳定、紧凑的执行合同；Extended tier 是推荐横向比较范围。Registry
可以比 Extended 更大，但“注册了多少方法”不是 benchmark contribution。每张榜只在
兼容 case 和相同 metric contract 上纳入方法，并保留 method/baseline/oracle 角色。

## Setting 选择原则

主 setting 不是场景枚举，而是能区分机制设计选择的有限集合：

- 每个 setting 对应清楚的决策问题和 evaluator-held evidence；
- 通用主 setting 至少有十个 extended 方法；威胁模型专用 setting 至少有六个兼容方法，且主榜只纳入论文定位匹配的方法；
- 至少有一个结构参数可形成响应曲线，而非只报告单点均值；
- 真实任务 utility、受控合成类型和理论边界 case 分层标注；
- setting 不为单一方法定制，新增方法无需修改 evaluator。

当前十个代表性 setting 及逐指标覆盖由 `datamechbench describe` 生成。其他细分
setting 仍可在 full configuration 中运行，但不抢占默认 benchmark 叙事。

## 一个标准 release 应包含什么

1. 机器可读 task/method/metric contract；
2. frozen cases、版本和数据/转换说明；
3. raw typed outcomes，而非只有汇总分；
4. evaluator 复算的性能、guardrail 和 N/A coverage；
5. method-setting coverage matrix 与来源/角色标记；
6. 代表性结构切片和 track-native resource report；
7. 独立的 privacy/security audit boards、coverage 和 N/A 原因；
8. 可安装代码、快速 reference run、manifest 和版本化结果概览。

这套组成达到典型 benchmark 所需的可用性和可比较性，同时把研发资源集中在机制
覆盖、setting 区分度和有用发现上，而不是继续增加低收益的复现仪式。

