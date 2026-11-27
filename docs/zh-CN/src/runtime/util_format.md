# src/celestialflow/runtime/util_format.py

> 📅 最后更新日期: 2026/11/26

`runtime/util_format.py` 提供通用格式化工具函数，包括字符串截断、表格渲染和按值聚类等。

## 主要函数

| 函数 | 说明 |
|------|------|
| `format_repr(obj, max_length)` | 安全截断对象字符串，自动转义换行和反斜杠 |
| `format_table(data, ...)` | 将二维数据渲染为文本表格，支持 `left` / `right` / `center` 对齐 |
| `cluster_by_value_sorted(input_dict)` | 按值聚类，按 value 升序排序 |

## format_repr

```python
def format_repr(obj: Any, max_length: int) -> str: ...
```

将对象格式化为字符串，自动转义换行符和反斜杠，超长时按 `前 2/3 + ... + 后 1/3` 截断：

- 先做 `str(obj)`，再把反斜杠加倍（`\` → `\\`）、把换行符替换为两个字符 `\` + `n`
- `max_length <= 0` 或长度未超限时原样返回（不截断）
- 截断时 `segment_len = max(1, max_length // 3)`，取前 `2 * segment_len` 个字符 + `...` + 末尾 `segment_len` 个字符

## format_table

```python
def format_table(
    data: list[Any],
    row_names: list[Any] | None = None,
    column_names: list[str] | None = None,
    index_header: str = "#",
    fill_value: str = "N/A",
    align: str = "left",
) -> str: ...
```

格式化二维数据为带边框的文本表格。支持自动生成 Excel 风格列名（A, B, ..., Z, AA, AB...）。

### 输入维度校验

`data` 必须能组织成二维表格：**每一行都必须是非字符串的可迭代对象**（`list` / `tuple` / `range` 等）。函数在渲染前会逐行检查，命中以下任一情况时抛出 `ConfigurationError`：

- 某一行是 `str` 或 `bytes`（字符串本身可迭代，但会被当成一行里的字符逐个展开，因此被显式拒绝）
- 某一行根本不是可迭代对象（例如 `int`、`None`）

```python
from celestialflow.runtime.util_errors import ConfigurationError
from celestialflow.runtime.util_format import format_table

format_table(["ab", "cd"])  # ✗ ConfigurationError：行是 str
format_table([[1, 2], 3])  # ✗ ConfigurationError：行 3 不可迭代
```

校验通过后，各行会被整体 `list(...)` 复制一份再参与渲染，因此传入的元组 / 生成器行不会被就地消费。

> 注意：**行与行之间长度不一致不算错误**。函数以最长行的列数作为表格宽度，短行尾部用 `fill_value` 补齐。所谓「维度校验」只针对「每行必须是可迭代容器」这一层。

### 其余渲染规则

- `data` 为空（`[]`）时直接返回字符串 `"表格数据为空！"`，不进入维度校验
- `column_names` 缺省时按 Excel 风格自动生成；传入但数量不足时，从当前长度继续补名
- `row_names` 缺省时用 `0..n-1` 作为行号；传入但数量不足时，从当前长度继续补 `range(len(row_names), len(data))`
- 行列长度不一致时用 `fill_value` 填充
- `align` 支持 `"left"` / `"right"` / `"center"`，未知取值回退为左对齐
- 首列固定为行号列，标题取 `index_header`

> 副作用：`column_names` 与 `row_names` 是**就地扩充**（`list.extend`）的。如果传入的是调用方自己的列表且长度不足，调用返回后这些列表会被加长；不希望在外部看到改动时请先自行拷贝。

## cluster_by_value_sorted

```python
def cluster_by_value_sorted(input_dict: dict[str, int]) -> dict[int, list[str]]: ...
```

按值聚类，结果按 value（整数键）升序排序。被 `TaskGraph._build_analysis()` 用于把 `{节点: 层级}` 聚合成 `{层级: [节点名]}`。

## 使用示例

```python
from celestialflow.runtime.util_format import (
    format_repr,
    format_table,
)

# format_repr：安全截断
print(format_repr("hello world", 50))  # hello world
print(format_repr("A" * 100, 30))  # AAAAAAAAAAAAAAAAAAAA...AAAAAAAAAA（20 + 3 + 10）
print(format_repr("a\nb", 50))  # a\nb（换行被转义为字面量 \n）
print(format_repr("A" * 100, 0))  # 不截断，返回完整 100 个 A

# format_table：表格渲染
data = [
    ["serial", 100, 2.34],
    ["thread", 100, 0.89],
]
table = format_table(
    data=data,
    column_names=["模式", "任务数", "耗时(s)"],
)
print(table)

# 行长度不一致：短行用 fill_value 补齐，不报错
ragged = format_table([[1, 2, 3], [4]], fill_value="-")
print(ragged)
```

```python
# 捕获行维度错误
from celestialflow.runtime.util_errors import ConfigurationError
from celestialflow.runtime.util_format import format_table

try:
    format_table([["a", "b"], None])
except ConfigurationError as exc:
    print(f"输入不是二维表格: {exc}")
```

## cluster_by_value_sorted 示例

```python
from celestialflow.runtime.util_format import cluster_by_value_sorted

input_dict = {"A": 2, "B": 0, "C": 2, "D": 1}
result = cluster_by_value_sorted(input_dict)
print(result)  # {0: ['B'], 1: ['D'], 2: ['A', 'C']}
```

## 注意事项

- 本文件是 `util_*` 模块，符号不在 `celestialflow.runtime` 的 `__all__` 中；但 `format_table` 被包根 `celestialflow/__init__.py` 再导出，可直接 `from celestialflow import format_table`。
- `format_table` 的错误统一使用 `runtime.util_errors.ConfigurationError`，属于配置类异常（`CelestialFlowError` 子类），便于与框架其他异常一起捕获。
