# DataMechBench r32 仓库版

从 DataValor 仓库根目录运行。第一次接触可先下载 [HTML 演示](../outreach/r29/index.html) 后本地打开，或读[一页实验地图](../outreach/ownership31/guide.pdf)。

## 无第三方依赖的入口

~~~bash
python -ISB benchmark/scripts/check_opening.py benchmark/outputs
python -ISB benchmark/scripts/compare_buyers.py benchmark/configs/buyer_example.csv
python -ISB benchmark/reproduction/verify_payouts_r30.py .
~~~

首例中卖家 4 的两份报价同时入选，收款从 1 到 2，测试命中数从 50/62 降到 46/62。第二项按客户身份区分共同客户、客户更替和成交分母的影响。第三项从演示内嵌得分独立复算九种付款规则。

## 运行研究面板

建议在独立的 Python 3.13 环境安装。以下使用 Linux shell。依赖安装需要本地缓存或网络，回放本身使用随仓派生结果。

~~~bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -c benchmark/reproduction/requirements-resources-cpu.lock -e . -e 'benchmark[resources,dev]'
export PYTHONPATH=benchmark/scripts:benchmark/src:src
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
python -B benchmark/scripts/overlap_trial.py benchmark/outputs --trace 43-63102 4 50 banzhaf fixed
python -B benchmark/scripts/overlap_trial.py benchmark/outputs --verify
python -B benchmark/scripts/overlap_checks.py benchmark/outputs --verify
python -B benchmark/scripts/payout_design.py benchmark/outputs --verify
python -B benchmark/outreach/chain30/chain.py benchmark/outputs --verify
python -B benchmark/outreach/ownership31/run.py .
python -B benchmark/scripts/replay_transfer.py benchmark/outputs
python -B benchmark/scripts/replay_linked.py benchmark/outputs/linked_v1
~~~

| 想验证的问题 | 实验单位与固定条件 | 看哪个结果 |
|---|---|---|
| 拆分会多收款吗 | 18 个分类任务，每个任务 3 次切分、8 位供方。固定记录并集与预算 | [付款变化](../outputs/audit_v1/overlap_results.json)和[九种规则](../outputs/audit_v1/payout_design.json) |
| 卖家结构改变后呢 | 同一批任务，改变供方规模与记录分组 | [五组对照](../outreach/ownership31/summary.json) |
| 谁承担后果 | 同一购买事件，两个参考集、三种学习器、两种评分规则、三种价值倍率 | [36 组逐任务结果](../outreach/chain30/results.json) |
| 怎样加入采购规则 | 只读规模、报价和预算，返回逐卖家付款 | [采购示例](../scripts/example_buyer.py) |

举例来说，三席等额支付时，两种评分方法的增收次数为 29 和 52。六席时为 194 和 166。三席且卖家规模不均、记录按特征分组时为 50 和 50。这些面板复用任务，分母分别为 432，不可合并为独立样本。市场变量与交易为模拟设定。

## 与独立归档版的路径对应

部分研究说明使用独立归档路径。仓库中的 code/benchmark 对应 benchmark，studies 对应 benchmark/outputs，demo 对应 benchmark/outreach/r29，chain 对应 benchmark/outreach/chain30，ownership 对应 benchmark/outreach/ownership31。目录后缀表示最初引入的版本。仓库版提供回放所需的派生输入和结果，原始第三方数据、独立归档的完整历史波次、论文管理文件及预装依赖另行管理。完整重训需按来源条款获取原始数据。

~~~bash
python -B -m pytest -q benchmark/tests/test_overlap.py benchmark/tests/test_market_exposure.py benchmark/tests/test_market_sensitivity.py benchmark/tests/test_market_audits.py benchmark/tests/test_linked_market.py benchmark/outreach/chain30/test_public.py
~~~
