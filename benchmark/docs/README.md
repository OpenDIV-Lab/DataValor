# DataMechBench 文档导航

[采购示例：交付 100 条，真正新增了多少可用记录？](usable_records.md)

默认阅读路径只保留 benchmark 的立意、范畴和可执行协议。论文稿件、venue checklist、
作者信息和投稿管理不存放在本代码库。

## 主线

0. [`benchmark_research_guide.md`](benchmark_research_guide.md)：研究对象、比较单位、指标含义及新实验使用路径；
1. [`core_contribution.md`](core_contribution.md)：唯一中心命题和三项技术贡献；
2. [`benchmark_scope.md`](benchmark_scope.md)：三个任务、八个维度、两级方法套件及 release 组成；
3. [`evaluation_protocol.md`](evaluation_protocol.md)：逐指标比较资格、聚合和证据等级；
4. [`../catalog/benchmark_definition.yaml`](../catalog/benchmark_definition.yaml)：机器可读事实源；
5. [`../README.md`](../README.md)：安装、运行、扩展与代码结构。

## 应用与复现

- [r32 仓库版运行说明](replay_r32.md)
- [实验地图](../outreach/ownership31/guide.pdf)

## 支撑协议

- `case_bank_protocol.md`：development/held-out case bank；
- `structural_response_protocol.md`：复制、集中度和厚度结构轴；
- `resource_and_incidence_protocol.md`：轨道原生资源与参与者影响；
- `source_hierarchy_protocol.md`：时间、数据集、来源和机构证据层级；
- `oracle_and_resolution_validity.md`：exact oracle 与指标分辨率；
- `induced_value_gold_protocol.md`：受控类型与真实语义的区别；
- `governance_and_ethics.md`：许可、隐私、风险与部署限制。

`reference_fidelity_*.md` 和 `sota_adapter_provenance.md` 保存逐方法来源和实现偏差。
其他 study/protocol 文档是支撑证据或扩展研究，不与核心贡献平铺。

## 维护规则

- 任务、setting、指标资格或方法 tier 先更新 `benchmark_definition.yaml`；
- 运行 `datamechbench describe` 刷新版本化 overview；
- 新实验若不改变三个任务，不增加新的“核心贡献”；
- `not_applicable`、`ineligible`、反例和边界结果不得删除；
- 生成数据、大型输出和论文内容不进入源码发布。
