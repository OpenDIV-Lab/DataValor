# DataMechBench：研究对象、比较口径与使用方式

DataMechBench 研究数据市场的决策规则：怎样把任务效用归因给数据拥有者，怎样在预算内选择并支付卖家，怎样撮合买卖双方。被评估的主体是带版本、参数和来源说明的**可执行机制实现**。下游模型用于测量数据效用；DataValor 的产品功能和网页系统不属于本 benchmark 的评分对象。

机器可读定义以 `catalog/benchmark_definition.yaml` 为准；实现来源见 `catalog/mechanisms.yaml`，指标公式、方向和单位见 `catalog/metrics.yaml`。

## 先确定要做的决定

| 任务 | 固定输入 | 机制输出 | 主要指标及单位 | 独立检查 |
|---|---|---|---|---|
| 贡献估值 | owner 划分、下游模型、训练/验证/测试切分和效用规则 | 每个 owner 的分数 | `utility_recovery`：与 deletion effects 的 Spearman 相关，[-1,1]；`topk_test_utility`：真实任务单位；corruption AUROC：[0,1] | 复制后 reward share、分数膨胀、utility calls、目标估值量 |
| 预算采购 | 报价、数据效用、硬预算 | 选中卖家、支付 | `oracle_ratio = U(S)/U(OPT)`；`realized_utility`：任务单位 | 支付是否完整、预算、指定成本下的 seller IR、有限报告域证据 |
| 双边交易 | 买方 bids、卖方 asks、可交易对象、指定价值/成本 | 匹配和 transfer | GFT / efficient GFT；损失的交易数量 | 双方 IR、WBB/SBB、负剩余交易、有限报告域证据 |

`utility_recovery` 是历史 ID，不能解释为恢复了多少比例的效用。Spearman 分数为负有明确含义；常数向量导致未定义时记 N/A。Shapley、Banzhaf 等目标量不同，不能仅靠“离普通 Shapley 多近”判定所有方法好坏。

采购的原始 utility ratio 可能被多数类准确率等基础效用抬高。原始结果另保留 `normalized_oracle_gain_ratio = (U(S)-U(empty))/(U(OPT)-U(empty))`；分母没有正增益时保持 N/A。它是解释增量效用的伴随指标，不事后替换已冻结的主指标。

## 三种资格分别报告

1. **可执行**：实现支持该 case 的任务、类型和输入。
2. **可评估**：该指标需要的输出和 evaluator evidence 均存在。例如，没有支付的选择算法仍可测效用，但不能判断卖家支付是否合理。
3. **决策可采纳**：在已经可评估的结果上，满足此次选择要求的预算、IR 或其他条件。约束失败是被测结果；缺证据不是通过，也不等同于性质失败。

比较先固定 task、case、指标方向与单位、来源假设、调参预算和随机化规则。保留方法、通用 baseline 和 oracle 的角色；oracle 是有限案例的参照上界，不能作为可部署机制取胜。三个任务不合成总分。

## 当前科学材料的关系

- Reference：6/6/5 个稳定方法，用于冻结核心比较与回放。
- Extended：17/14/13 个 track slots，用于更广的同任务比较。注册数、成功运行数、可评估数和符合约束数分别统计。
- 原 v1/v2：保留历史结果、反例和区间标签，不用新实验覆盖旧波次。
- `direct_market_decisions_v1`：新的探索性采购研究，14 个方法、216 cases、4968 次执行。
- `privacy_security_current`：用当前稀疏面板规则刷新旧原始结果的报告，不是新增实验。三个仅有一个完整 primary method 的面板显示 `evidence_only_sparse_panel`。

新确认性分析默认同时要求区间与 Holm 校正检验支持。`decision_rule="legacy_interval"` 只用于旧 v1/v2 回放；种子、参数点或同平台的多个 price modes 不增加独立机构样本数。

## 数据市场研究如何复现

新的采购面板用 DaDaDa 中五个平台、八个平台×价格模式的标价形状，配合三份固定 OpenML 数据的 owner utility games。预算为总指定成本的 0.2/0.4/0.6。价格在每个 cohort 内归一化，不能跨订阅、买断和按量直接比较金额。

观察到的是标价分布和任务效用；owner 分组、成本代理、预算以及价格与数据效用的对应关系由协议指定。正向、负向和固定置换三种分配保留同一成本多重集。验证集用于机制输入与选择，测试集仅用于事后评价。IR 也只相对于指定成本成立。

```bash
PYTHONPATH=benchmark/src:src python benchmark/scripts/run_market_decisions.py \
  --data-root /path/to/source-data-root \
  --output benchmark/outputs/direct_market_decisions_v1

PYTHONPATH=benchmark/src:src python benchmark/scripts/run_market_decisions.py \
  --verify --output benchmark/outputs/direct_market_decisions_v1
```

首次运行需要数据根目录中的 `benchmark/data/heldout/raw/openml` 和经来源校验的 `dadada_price_profiles.json`。输出保留完整 utility tables、protocol、raw outcomes 和逐 case 结果；后续 `--verify` 无需重新下载数据或训练模型，会独立重建分析并核对输出。

旧的六方法 direct-market study 继续保留。新面板中新增的比较包括 JT-RANDOM-TM、BFM-VM、两种 TripleEagle、proportional-share、VCG、uniform posted offer 和 reverse second price；它们仍按各自来源角色和适用假设解释。

## 有用发现应交给使用者什么

输出不是“某方法永远第一”，而是决策材料：候选集合、约束失败原因、未观察经济关系的敏感性、迁移到新平台后的失败与效用损失、查询成本和需要补采的信息。当前新研究表明标价形状不足以固定推荐，且训练侧通过约束不保证新平台也通过。跨平台平均排名必须配合目标平台检查。

仍需补强：独立的数据市场任务和更直接的经济语义、同威胁模型下足够密集的隐私采购比较、参数预算与质量成本联合展示、更新后仍保留区分度的测试集合，以及新读者和新方法接入者能实际完成的使用流程。公开 artifact 是交付要求；采纳人数、公开服务或 DOI 不能替代科学证据。


## 本轮实质扩展

见 [任务、查询预算和可复用许可研究](substantive_enhancement_2026-12-23.md)。新增56个跨任务owner games、15,456次采购执行、5,376个许可分配和144个匹配隐私预算输出，保持与旧确认性波次分离。新的面板中跨平台选择没有约束失败，不能把旧“16→1”泛化；全部56个ML效用表都不满足单调性和次模性，机制保证应先经过假设检查。
