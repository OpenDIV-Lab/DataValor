# DataMechBench

[复现六个采购机制、数量基线与卖家退出实验](docs/transfer_workflow.md) · [查看逐项证据](outputs/transfer_checks_v1)

买家选择哪些数据，如何向卖家分配预算，成本变化后能收到哪些数据？在同一笔采购中，DataMechBench 记录选择、逐人收款和最终预测效果。13 个分类来源的模拟采购可以直接回放。固定已选卖家与总支付后，18 项准确率差异只需查询 918 个非空交付结果中的 608 个。详见[查询计划与复现实验](docs/transfer_workflow.md)。

**r32 研究复现** · [一页实验地图](outreach/ownership31/guide.pdf) · [仓库版运行说明](docs/replay_r32.md)

下载后直接打开 [交互演示](outreach/r29/index.html)，切换卖家、重叠比例和评分方法，查看同一笔交易中的得分、收款、交付效果与客户损失。各面板的输入条件和解释范围见[市场实验说明](docs/market_audits.md)。

DataMechBench 是 DataValor 中面向**数据估值与定价机制设计**的 Python benchmark。

它的核心 novelty 很直接：**把数据市场方法作为完整机制评估，而不是只比较一个分数。**
每次比较同时保留机制输出、评估者掌握的信息、经济约束和实现来源：

\[
M=(\text{score},\text{allocation},\text{payment},
\text{evaluator-held types},\text{constraints},\text{provenance}).
\]

只有当某个指标所需的输出能力和评估证据同时存在时，方法才进入该指标的比较。
缺失支付、缺失真值、不适用指标和不可审计性质都是正式状态，不能用零值补齐。
这一“完整机制 + 合取资格”合同是项目的中心贡献；规模审计、变形检查和来源记录
用于验证合同，不再被包装成额外 novelty。

- 公开任务合同：[`catalog/benchmark_definition.yaml`](catalog/benchmark_definition.yaml)
- 范畴与组成：[`docs/benchmark_scope.md`](docs/benchmark_scope.md)
- 核心技术主线：[`docs/core_contribution.md`](docs/core_contribution.md)
- 评估协议：[`docs/evaluation_protocol.md`](docs/evaluation_protocol.md)

研究对象、评估主体、指标单位和使用流程统一见
[`benchmark_research_guide.md`](docs/benchmark_research_guide.md)。
## 本轮可运行交付

安装后的最小端到端示例无需下载数据：

```bash
datamechbench quickstart --output /tmp/my-benchmark
datamechbench quickstart --verify --output /tmp/my-benchmark
```

本仓库提供 0.5.0rc1 实现、[比较合同](catalog/resource_extension_contract.json)及 r32 研究回放数据。历史实验的全量原始输入和独立归档包另行管理。

## 三个任务，而不是一个混合总榜

| 任务 | 决策问题 | Reference / Extended | 代表性结构轴 |
|---|---|---:|---|
| 数据贡献估值 | 哪些数据所有者对固定下游任务有贡献，归因是否会被复制或污染改变？ | 6 / 17 | owner replication、corruption severity |
| 预算约束数据采购 | 在硬预算下应选择哪些卖家并支付多少，才能获得尽可能高的数据效用？ | 6 / 14 | seller concentration、budget pressure |
| 双边数据交易 | 双边机制在满足参与者理性和预算平衡时能保留多少有效交易增益？ | 5 / 13 | market thickness、bid-ask geometry |

Extended 主比较套件的规模为 **17 / 14 / 13**。Reference tier 冻结 17 个
source-linked 稳定方法，用于快速执行和发布验证；Extended tier 提供论文机制、经典机制、
常见 baseline 和 oracle 的更宽横向比较。不同角色始终显式标注。

三个任务的 estimand、约束和资源单位不同，因此 DataMechBench 不提供跨轨道总分或
总冠军。方法只在相同任务、兼容 setting 和相同指标合同内排名。

## 八个互不替代的评估维度

| 维度 | 回答的问题 |
|---|---|
| Decision performance | 方法在本轨道获得多少任务效用、采购效用或 gain from trade？ |
| Economic constraints | 预算、支付完整性、IR、WBB/SBB 是否满足？ |
| Strategic evidence | 在声明的有限报告域中是否找到有利偏离或复制收益？ |
| Privacy evidence | 隐私机制在声明的 epsilon/delta 或安全计算威胁模型下保留多少估值/市场效用？ |
| Security robustness | 针对效用噪声、复制或高估攻击设计的机制，在对应攻击模型中保留多少稳健性？ |
| Structural response | 结果如何随复制、集中度、预算压力和市场厚度变化？ |
| Resource use | 消耗多少 utility calls、oracle calls、reports 或 clearing passes？ |
| Provenance | 对应哪篇论文或仓库，属于 exact、adapter、variant、baseline 还是 oracle？ |

性能不能覆盖约束失败，有限域无反例也不能写成一般 incentive theorem。普通机制的
transcript 泄露、单边误报和约束失效仍作为诊断，但不会因此被列为隐私/安全主方法。

## 隐私与安全榜单

`privacy_security_leaderboard.csv` 和对应 Markdown 只比较把隐私或安全作为核心贡献的
数据估值定价机制。隐私研究覆盖包括或不限于 DP-TKNN、private KNN-Shapley、Layered DP
Shapley、FairQuery、MinCostAuction、SingleMindedQuery、Take-It-or-Leave-It survey、
correlated-cost privacy auction、recommender privacy auction 和 Accuracy for Sale。安全
方法包括 Data/Weighted Banzhaf、Beta Shapley、Volume/Robust Volume Shapley，以及以
Shapley、Banzhaf 和 Beta 为基准的 DeRDaVa 与 Risk-DeRDaVa。普通 Shapley/KNN/TNN
只在原论文需要时作为明确标注的 comparator。

准入目录逐项记录论文主张、protected object、threat model、实现保真度、setting 和
指标。Secure Forward-Influence、distributionally robust valuation、Truth-Shapley 等
尚缺完整论文协议的工作保留在 research coverage 表中，不用普通 baseline 冒名替代，
也不以零分进入排序。不同 protected object 和 threat model 的子面板不合成总分。

当前 literature-qualified pool 在 privacy-first 与 security-first 两个方向各收录 17 个
主方法对象。隐私方向包括 5 个 `executable_primary`、5 个
`executable_algorithmic_core` 和 7 个 `catalogued_requires_setting`；安全方向包括 11 个
`executable_primary` 和 6 个 `catalogued_requires_setting`。其中，完整 paper-setting、
正式保证和主张指标均可执行的方法标为
`executable_primary`；只复现论文中算法核心、但尚缺敏感度推导、个性化隐私发布或完整
战略协议的方法标为 `executable_algorithmic_core`，可运行但不排名。除分面 rank 外，
报告同时生成 threat-model case matrix、约束感知 Pareto frontier 和注册对比发现；研究
覆盖、算法核心覆盖与可排名覆盖分开统计。

子面板只有在同一 protected object、threat model 和 setting 下至少存在两个完整主方法，
且二者都覆盖全部配置用例时，才生成 rank 或 Pareto-frontier 结论。只有一个完整方法的
固定预算、固定精度和方差菜单面板仍保留实测结果，但标为 evidence-only；
`privacy_security_panel_coverage.csv` 会把这种证据密度不足与运行缺失区分开。

## 查看 benchmark 定义

安装后可以在不运行实验的情况下查看任务、setting、方法角色和逐指标资格：

```bash
pip install -e . -e ./benchmark

datamechbench describe --format markdown
datamechbench describe --format json --output /tmp/datamechbench-overview.json
```

版本化概览同时保存在：

- [`reproduction/benchmark_overview.md`](reproduction/benchmark_overview.md)
- [`reproduction/benchmark_overview.json`](reproduction/benchmark_overview.json)

## 方法覆盖

Reference tier 包含：

- Valuation：Exact/TMC Shapley、Banzhaf、KNN-Shapley、Volume Shapley、Robust Volume Shapley；
- Procurement：Generalized Proportional Share、CGL deterministic/randomized、Jalaly--Tardos Greedy-TM/Random-EOM/Deterministic-EOM；
- Trading：McAfee、Trade Reduction、SBBA、Lottery-MUDA、Vickrey-MUDA。

Extended tier 进一步纳入 Beta Shapley、Data-OOB、AME、Stratified Shapley、
Gradient Cosine、Least Core、Influence Function、TracIn；Jalaly--Tardos
Random-TM、BFM-VM、TripleEagle、VCG 和 posted-offer 类机制；以及 efficient
clearing、VCG double auction、pay-as-bid、k-double 和 random-sampling 类机制。
完整、可执行的方法 ID 以公开任务合同为准。

## 运行 reference release

验证已跟踪的参考发布：

```bash
PYTHONPATH=src:benchmark/src python \
  benchmark/scripts/reproduce_reference_core.py \
  --verify-only \
  --report benchmark/reproduction/reproduction-report.json
```

重新执行 17 个 reference 单元并核对科学摘要：

```bash
PYTHONPATH=src:benchmark/src python \
  benchmark/scripts/reproduce_reference_core.py \
  --run --report /tmp/datamechbench-reference-report.json
```

运行分层资源与表示合同检查：

```bash
PYTHONPATH=src:benchmark/src python benchmark/scripts/build_scaling_contract.py
PYTHONPATH=src:benchmark/src python benchmark/scripts/run_metamorphic_audit.py
```

Reference release 是安装与 evaluator 合同的快速检查面：17 条参考结果、三层共 77 个
规模执行单元和 method-complete 表示检查。Exact 层完整覆盖 17 个主榜机制；research
与 practical 层只运行预先声明的可扩展方法，最大覆盖 128 个数据所有者、24 个卖家和
每侧 1024 个交易参与者。采购 headline 机制需要计算临界支付，当前诚实上限为 24 个卖家，
不以未入主榜的轻量 baseline 代替。后两层是确定性合成压力测试，不冒充真实市场证据；更大的结果矩阵应作为
独立、版本化的 evidence release 发布。

参数选择由 `catalog/evaluation_budget.yaml` 约束：Reference 使用冻结默认值且不调参，
Extended 每个 method-setting 最多使用 20 次 development-only trial，两者均禁止使用
held-out 结果选参。`catalog/evaluation_ledger.yaml` 将这些规则绑定到实际配置、方法集、
seed、外部数据声明与观测选择次数；紧凑 Reference 明确只是 smoke verification，当前
三 seed 的 Extended evidence 才标为 paper comparison。`catalog/evidence_release.yaml` 则分开声明已跟踪的 held-out
协议/证据清单与仓库外生成结果；结果缺失时校验会返回精确重建命令。

## 运行自定义比较

```bash
datamechbench run --config benchmark/configs/mvp.yaml
```

`extended_core.yaml` 在十个代表性 setting 上运行 17/14/13 的推荐宽主比较；
`extended_evidence.yaml` 在完整的 110 个非 pilot 代表性 case 上使用三个 seed；
`privacy_security_evidence.yaml` 专门执行论文定位匹配的隐私/安全方法、comparator 和
clean-reference/attack 指标；一般机制的有限报告域诊断仍保留但不进入两个主榜；
`full.yaml` 则展开全部兼容方法和 case。新增方法应实现 `ValuationMethod`、`ProcurementMethod` 或
`TradingMethod` 协议，并提供：

1. `MethodSpec`、family、capability、case compatibility 和方法角色；
2. 论文或开源仓库、版本、许可证、算法位置及已知偏差；
3. 至少一个 golden/parity case；
4. 标准化 score 或 allocation/payment outcome；
5. 不支持指标的显式 N/A，而不是伪造默认输出。

第三方结果包由可信 evaluator 复算：

```bash
datamechbench validate-submission --submission path/to/submission
datamechbench evaluate-submission \
  --submission path/to/submission \
  --output path/to/trusted-evaluation.json
```

## 代码结构

```text
benchmark/
├── catalog/                  # 任务、方法、指标、引用和发布合同
├── configs/                  # 可执行实验配置
├── docs/                     # 范畴、协议和实现说明
├── evidence/                 # 小型来源与一致性记录
├── reproduction/             # reference manifest、概览和参考结果
├── scripts/                  # 构建、运行和验证入口
├── src/datamechbench/        # runner、setting、evaluator 和 report
├── submission_template/      # 方法结果提交模板
└── tests/                    # 单元与合同测试
```

可复用机制实现位于 `src/datavalor`；benchmark 专用 setting、adapter 和 evaluator
位于 `benchmark/src/datamechbench`。生成输出、大型数据和论文稿件不进入源码发布。

## 解释范围

DataMechBench 支持同轨机制比较、机制研发、约束诊断、论文结果核对和部署前候选筛选。
它不能从挂牌价恢复私有保留价，也不会把合成类型写成真实报价。任何涉及真实参与者
补偿、市场准入或自动交易的应用，仍需独立的法律、隐私、安全与申诉流程。

[Follow a purchase from data valuation to model licensing](docs/linked_workflow.md) · 12 regression sources, five auctions and a volume-matched pricing control. The same replay checks six procurement mechanisms at two seller counts.
