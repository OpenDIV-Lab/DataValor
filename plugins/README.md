# 给 DataValor 加一个自己的组件

假设你写了一个统计记录数的指标，想让同事装好包就能用。可以在自己的 Python 包里声明一个入口（entry point）。应用启动时调用一次 `discover_plugins()`，DataValor 会自动找到已安装的扩展，把它们放入对应的注册表。无需改动 DataValor 源码。

## 从一个小例子开始

新建一个空目录，放入下面两个文件。

**pyproject.toml**

```toml
[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[project]
name = "my-datavalor-metrics"
version = "0.1.0"
dependencies = ["datavalor"]

[project.entry-points."datavalor.data_eval.metrics"]
"example.count" = "my_metrics:Count"

[tool.setuptools]
py-modules = ["my_metrics"]
```

**my_metrics.py**

```python
from datavalor import ComponentSpec
from datavalor.data_eval import MetricResult, QualityMetric, ScoreDirection


class Count(QualityMetric):
    spec = ComponentSpec("example.count", "0.1.0", "data_eval", "quality_metric")

    def compute(self, product, request, context):
        rows = request.options["records"]
        return MetricResult(
            self.spec.name, "size", request.scope, len(rows), ScoreDirection.DESCRIPTIVE
        )
```

在 DataValor 仓库根目录运行以下命令，把第二行的路径换成你刚建的目录。

```bash
python -m pip install -e .
python -m pip install /path/to/my-datavalor-metrics
echo '{"uri":"data/examples/text.jsonl"}' > count-config.json
datavalor evaluate --discover-plugins --metric example.count \
  --config count-config.json --output count-result.json
cat count-result.json
```

示例文件有两条记录，结果应为 `{"name": "example.count", "value": 2, "statistics": {}}`。如果只想用内置指标，可以省略 `--discover-plugins`。两个参数都省略时，仍按原来的方式计算词汇多样性。

在 Python 里也可以直接使用注册表。

```python
from datavalor import discover_plugins
from datavalor.data_eval import QUALITY_METRICS

added = discover_plugins()
metric = QUALITY_METRICS.create("example.count")
print(metric.spec.name)
```

## 其他组件该放在哪里？

| 扩展 | 入口组 | 继承的类 | ComponentSpec.kind | 注册表 |
|---|---|---|---|---|
| 质量指标 | `datavalor.data_eval.metrics` | `QualityMetric` | `quality_metric` | `QUALITY_METRICS` |
| 估值器 | `datavalor.data_value.valuators` | `DataValuator` | `valuator` | `VALUATORS` |
| 定价模型 | `datavalor.data_price.models` | `PricingModel` | `pricing_model` | `PRICING_MODELS` |
| 定价机制 | `datavalor.data_price.mechanisms` | `PricingMechanism` | `pricing_mechanism` | `PRICING_MECHANISMS` |

入口指向能无参创建的具体类。入口名必须与 `spec.name` 一致，带点的名称需要在 TOML 中加引号。把 `spec` 写成类属性可延迟实例化。已有的 `@property` 写法也可以用，发现时会创建一次实例读取元数据。

只在信任已安装扩展的环境中启用发现，因为它会导入第三方 Python 代码。普通的 `import datavalor` 不会主动加载插件。请在冻结注册表前完成发现。重复调用时，返回值只包含本次新注册的组件。若遇到名称冲突、接口不匹配、加载失败或无法写入冻结的注册表，本批次不会写入任何组件。插件自身执行的代码和副作用由插件负责。

## 只想试一个本地文件？

原来的 `--plugin-file /path/to/plugin.py` 仍可用。文件可在加载时自行注册组件。对应的 Python 函数是 `datavalor.cli.main.load_plugin`。
