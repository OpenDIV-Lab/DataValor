# 这次交付，真正新增了多少可用记录？

两家供应商报价相同，都能交付 100 条记录。甲能带来 30 个此前没有的可用编号，乙能带来 45 个。如果你想补充新样本，乙的新增可用记录占比更高（45% 对 30%）。如果目标是提高预测准确率，还要看模型实际表现。

## 怎么算

先约定统一的记录编号和可用条件，例如“地址和日期都齐全”。把本次入选卖家的交付合在一起，按下面的口径计算 `new_usable_record_share`。

- 分子是至少有一条记录可用、且采购前没有的不同编号数。两个卖家交付了同一编号，最多计一次。
- 分母是本次实际交付的总行数。重复、已有和不可用的记录都计入分母。
- 比值在 0 到 1 之间，越高表示每交付一行带来的新可用编号越多。交付 100 行，其中有 30 个符合条件的不同编号，结果为 0.30。

例如，买家已有 A，甲交付 A 和 B，乙交付 B、C 和 D，其中 D 不可用。新增的可用编号只有 B 和 C，五行中占两行，即 40%。

## 跑一下这个例子

安装好 [DataMechBench](../README.md) 后，在 Python 中运行以下代码。示例使用虚构编号。

```python
from datamechbench.metrics import new_usable_record_share

delivery = {
    "existing_ids": ["A"],
    "by_seller": {
        "s1": [{"id": "A", "usable": True}, {"id": "B", "usable": True}],
        "s2": [
            {"id": "B", "usable": True},
            {"id": "C", "usable": True},
            {"id": "D", "usable": False},
        ],
    },
}
print(new_usable_record_share(delivery, ["s1", "s2"]).to_dict())
```

输出为 `{'value': 0.4, 'applicable': True, 'reason': None}`。

在采购评测中，把上面的 `delivery` 放到评估方的 `ProcurementCase.metadata["delivery_records"]`。评估器会根据 `MarketOutcome.selected_ids` 选取对应卖家的交付明细。原有用例省略该字段时，结果保持不变。使用前请统一不同来源的编号，避免同名编号代表不同记录。请勿在公开用例中放入个人身份信息。

| 情况 | 如何报告 |
|---|---|
| 已交付，但没有新可用记录 | 0 |
| 所有入选卖家的交付列表均为空，或没有入选卖家 | 未交付（`no_delivery`） |
| 缺少已有编号列表，或有入选卖家未提供交付列表 | 证据不足（`missing_delivery_records`） |
| 编号不是非空字符串，或可用标记不是布尔值 | 明细无效（`invalid_delivery_record`） |

没有已有记录时明确填写 `existing_ids: []`。已确认某卖家没有交付时，为该卖家填写空列表。后三种状态均返回空值，汇总时分别报告次数。对有效结果先按用例平均重复运行，再对用例等权平均。

已有的 `duplicate_spend_ratio` 关注花在重复数据包上的钱。这里按实际交付行数计算。比较采购方案时，建议同时检查总支出、是否超预算和实际任务效果，避免只看比例而忽略交付量。
