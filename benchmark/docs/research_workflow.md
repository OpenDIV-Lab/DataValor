# 用 DataMechBench 回答三个研究问题

DataMechBench 将任务效用、机制输出和经济条件联结在一次评估中。下面给出可直接运行的入口、应查看的文件和结果单位。命令从源码仓库根目录执行，使用已安装 `datamechbench[resources]==0.5.0rc1` 的 Python 环境；新分析脚本位于源码的 `benchmark/scripts/`，并设置 `PYTHONPATH=benchmark/src:src`。依赖版本和离线 wheelhouse 随冻结发行提供。

| 研究问题 | 入口 | 主要输出 | 结果的用途与单位 |
|---|---|---|---|
| 哪些购买满足预算和参与要求？ | `datamechbench quickstart`；新方法用 `evaluate-submission` | 保存案例、原始结果、支付/IR/预算检查及验证记录 | 对一次方法×案例运行，联读任务表现与经济条件 |
| 选择目标与独立预测收益如何连接？ | `independent_holdout.py`；`objective_gap.py` | `summary.json`、`cases.csv`、`families.csv`、`split_families.csv` | 同预算子集上的目标差距、并列解范围；按来源汇总，划分嵌套在来源内 |
| 报告和随机化规则怎样影响结果？ | `datamechbench reproduce-paper --finite-audit` | `execution_report.json`、`finite_report_audit.json`、两波重放记录 | 在声明的报告网格和随机化估计量下定位收益变化，检查实现与制度要求 |

## 1. 运行一个完整的购买案例

```bash
datamechbench quickstart --output /tmp/dmb-start
datamechbench quickstart --output /tmp/dmb-start --verify
```

第一条拟合捆绑的公开 ML 任务并执行包含分配与支付的案例，保存52条科学记录、30次模型拟合和4个案例；第二条重新检查已有输出及科学摘要。查看结果时，把所购数据的任务效用、每位参与者的总支付、卖家IR和预算检查放在一起。完整付款、缺失收据和明确零付款有各自的证据语义。

新方法先参照 `benchmark/submission_template` 声明方法能力、案例和原始输出，再调用：

```bash
datamechbench validate-submission --submission /path/to/submission --output /tmp/dmb-submission-check.json
datamechbench evaluate-submission --submission /path/to/submission --output /tmp/dmb-trusted-results.json
```

`validate-submission` 检查提交格式，`evaluate-submission` 从原始输出重算受信指标。源码扩展入口为 `benchmark/src/datamechbench/registry.py`，案例配置位于 `benchmark/configs/`。

## 2. 量化目标对齐与划分稳定性

本轮分析完整复用 `representation_sensitivity_v1` 的六个变体：四个来源、三次划分、ordinal/one-hot设计表示，保留两类卖家分组、两个宽度以及全部价格和预算设置。任务预测模型在两种设计表示中固定为one-hot。

```bash
PYTHONPATH=benchmark/src:src python -B benchmark/scripts/objective_gap.py --source benchmark/outputs/representation_sensitivity_v1 --output /tmp/dmb-gap
PYTHONPATH=benchmark/src:src python -B benchmark/scripts/objective_gap.py --source benchmark/outputs/representation_sensitivity_v1 --output /tmp/dmb-gap --verify
```

现有冻结结果也可直接核验：

```bash
PYTHONPATH=benchmark/src:src python -B benchmark/scripts/objective_gap.py --output benchmark/outputs/objective_stability_v1 --verify
```

- `cases.csv`：每个案例的可负担子集数、特征并列解数、特征/任务最优值以及确定性、最有利和最不利并列解的任务差距。
- `families.csv`：每来源×表示×分组的三次划分均值和范围。
- `split_families.csv`：保留全部48个来源×划分×表示×分组汇总。
- `summary.json`：完整性、24对IID游戏和1,152对成本案例的身份核对，以及分层均值、逐来源剔除范围、完整256次来源重采样的描述性区间。

四种设置的平均目标差距分别为5.33、5.19、4.26、4.18个准确率百分点；全部48个来源级划分汇总的差距为正，即使选择特征并列解中任务表现最好的一个仍成立。逐来源剔除的均值范围为3.70–6.07个百分点，提供对来源组成的敏感性检查。

任务最优值是同一有限测试集上可负担子集的最大记录准确率；多划分分析显示这一诊断在改变训练/测试分区后的稳定范围。来源、平台、价格模式按层级等权；成本配置与随机种子嵌套在来源中。单一数值应与逐来源结果和划分范围一起使用。

绘制用于论文的图：

```bash
PYTHONPATH=benchmark/src:src python -B benchmark/scripts/plot_objective_gap.py --study benchmark/outputs/objective_stability_v1 --output /tmp/dmb-gap-figure
```

## 2.1 验证集选择与独立测试：把目标诊断连接到预测收益

新增 `independent_holdout.py` 对原面板全部13个分类数据源使用三组新划分和两类预测器。先冻结选择，再评分测试集：

```bash
PYTHONPATH=benchmark/src:src python -B benchmark/scripts/independent_holdout.py --phase select --study /tmp/dmb-independent --cache /tmp/dmb-independent-cache --workers 4
PYTHONPATH=benchmark/src:src python -B benchmark/scripts/independent_holdout.py --phase evaluate --study /tmp/dmb-independent --cache /tmp/dmb-independent-cache
PYTHONPATH=benchmark/src:src python -B benchmark/scripts/independent_holdout.py --phase verify --study /tmp/dmb-independent
```

`select` 阶段需要按 `feature_source_fetch_plan.json` 准备原始输入，可用既有 `fetch_feature_sources.py --root . --fetch` 获取并验证。该阶段拟合子集预测器，只用特征和选择验证集准确率决定掩码。156个模型库、14,976个成本案例的全部选择及缓存输入哈希先封存，`evaluate` 才计算测试准确率。参考选择使用评估者的验证标签；买方的特征选择遵循原信息合同。

- `selection/plans.jsonl`：封存的特征选择、验证集选择和验证集最有利特征并列解。
- `selection/games/`：训练/验证/测试索引、卖家划分、验证准确率表和特征目标表。
- `selection/freeze.json`：选择清单、模型记录和私有缓存的封存哈希。
- `evaluation/cases.csv`：带符号的独立测试差距、回溯差距及事后测试集选优增量。
- `evaluation/families.csv`：全部52个来源×预测器×卖家分组的均值和三次划分范围。
- `evaluation/games/`：测试准确率及逐例正确性数组，供无需原始数据的结果重放使用。

测试差距定义为：验证集选出的参考子集的测试准确率，减去特征选出的子集的测试准确率。它保留正、负和零。回溯差距使用同一测试集上最好的可负担子集；二者的差值记录事后选优增量。

| 预测器 | 卖家分组 | 独立测试平均差距，百分点 | 事后测试集选优增量，百分点 |
|---|---|---:|---:|
| 逻辑回归 | 随机 | 0.39 | 4.11 |
| 逻辑回归 | 聚类 | 2.30 | 2.77 |
| 随机森林 | 随机 | -0.46 | 4.89 |
| 随机森林 | 聚类 | 1.87 | 3.49 |

这个对照把卖家组合、预测器和评价方式变成可直接分析的实验轴。聚类设置同时改变数据包组成及其规定的成本对齐；每个设置内部的候选子集使用相同成本与预算。来源均值、划分范围和来源重采样区间保留在结果中。

冻结结果可只读检查：

```bash
PYTHONPATH=benchmark/src:src python -B benchmark/scripts/independent_holdout.py --phase verify --study benchmark/outputs/independent_holdout_v1
```

发行包中把脚本路径换为 `code/benchmark/scripts/independent_holdout.py`，研究目录换为 `studies/independent_holdout_v1`。`verify` 无需原始数据或临时缓存；重新拟合使用新的研究目录和缓存目录。临时缓存与可分发的研究结果分开保存。

## 3. 检查报告行为和随机化合同

```bash
datamechbench reproduce-paper --evidence-root benchmark/outputs --output /tmp/dmb-report-audit --mode metrics --finite-audit --max-seconds 180
```

`execution_report.json` 给出完成状态、资源预算及每波输出重放记录；`finite_report_audit.json` 给出方法、报告域、种子/精确期望范围、最大偏离收益和反例。应按同一估计量比较：预先公布种子时的反事实与报告后抽签的期望收益分别回答不同的制度问题。选择 `--mode full` 可追加模型拟合与机制执行；机制效用调用上限用 `--max-utility-calls` 设置。

## 冻结发行包中的路径

源码版的 `benchmark/outputs/` 在发行包中对应 `studies/`。在解压后的发行根目录执行分析，可使用：

```bash
PYTHONPATH=code/benchmark/src:code/src python -B code/benchmark/scripts/objective_gap.py --source studies/representation_sensitivity_v1 --output /tmp/dmb-gap
```

历史重放相应使用 `--evidence-root studies`。分析输出要求新目录；`--verify` 用于只读重算。原始结果、输入清单和代码快照均保留哈希，便于比较研究改动。
