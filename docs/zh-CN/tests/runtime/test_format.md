# tests/runtime/test_format.py

> 📅 最后更新日期: 2026/11/26

## 作用
验证 `celestialflow.runtime.util_format` 中的 `format_repr` 和 `format_table` 两个格式化函数，确保字符串截断表示、表格渲染输出的正确性，以及表格输入维度校验的拒绝行为。

## 核心测试对象
- `format_repr`: 将超长字符串按"首 2/3 + ... + 尾 1/3"规则截断，并转义特殊字符。
- `format_table`: 将二维数据渲染为带边框的 ASCII 表格，支持自定义行列名称、填充值和对齐方式；非法表格输入抛出 `ConfigurationError`。
- `ConfigurationError`: 一维输入或字符串行等非二维表格数据统一抛出的自定义配置异常。

## 测试覆盖矩阵

| 测试类 | 用例数 | 覆盖目标 |
|--------|--------|---------|
| `TestUtilFormat` | 11 | `format_repr`（不截断/截断/边界/转义）；`format_table`（空数据/基本/自定义名称/填充值/对齐方式/一维数据拒绝/字符串行拒绝） |

## 关键测试场景

### `format_repr` — 字符串截断表示
1. **不截断**: 短文本原样返回，不超过截断长度时不处理。
2. **截断**: 超长文本按首 2/3 + `...` + 尾 1/3 规则截断；本用例 `max_len=30` 时结果为 33 个字符（`20 + 3 + 10`）。
3. **边界**: 最小截断长度（`max_len=3`）下正确保留首尾字符。
4. **转义**: 特殊字符（`\n`、`\` 等）被正确转义为可见形式。

### `format_table` — 表格渲染
1. **空数据**: 空列表返回 `"表格数据为空！"` 提示。
2. **基本表格**: 二维数据自动生成带序号的表格，列名默认 A、B、C...
3. **自定义名称**: 支持 `row_names` 和 `column_names` 参数定制行列标签。
4. **填充值**: 行长度不一致时用 `fill_value` 补齐缺失单元格。
5. **对齐方式**: 支持 `align="left"` 和 `align="right"` 控制列对齐。
6. **拒绝一维数据** (`test_format_table_rejects_one_dimensional_data`): `format_table([1, 2, 3])` 中每个元素是整数而非可迭代行，应抛出 `ConfigurationError`，消息匹配 `"2D list"`。
7. **拒绝字符串行** (`test_format_table_rejects_string_rows`): `format_table(["ab", "cd"])` 中的字符串行不应被拆成字符表格，应抛出 `ConfigurationError`，消息匹配 `"non-string iterable"`。

## 测试重点与关键断言
- **格式契约**: 正常路径直接比对各格式化函数的完整输出字符串，而非只检查片段，确保边框、列宽、内边距与对齐方向都不漂移。
- **截断边界**: `max_length <= 0` 或文本未超长时原样返回；截断结果长度不超过 `max_length + 3`（`max_length=30` 时为 33）。
- **转义顺序**: 反斜杠与换行先转义再截断，断言比较的是转义后的字面量。
- **输入维度校验**: 空列表走"表格数据为空"分支；一维数据与字符串行在渲染前被拒绝，统一抛 `ConfigurationError`，避免把标量/字符错误地当作二维表格。
- **不规则行仍允许**: 行长度不一致不是错误，而是用 `fill_value` 补齐（见 `test_format_table_fill_value`），因此测试中不存在"维度不一致报错"的用例。

## 运行方式

```bash
# 全部执行
uv run pytest tests/runtime/test_format.py -v

# 仅运行 format_repr 测试
uv run pytest tests/runtime/test_format.py -k "repr" -v

# 仅运行 format_table 测试
uv run pytest tests/runtime/test_format.py -k "table" -v
```

## 性能参考

| 测试 | 耗时 |
|------|------|
| `TestUtilFormat` | < 0.1s（纯字符串操作） |

## 重要细节
- `format_repr` 的截断算法为：`segment_len = max(1, max_length // 3)`，取前 `2 * segment_len` 字符、`...`、后 `segment_len` 字符；`max_length <= 0` 或文本未超长时原样返回。
- 转义先于截断执行：反斜杠与换行分别变为 `\\`、`\n` 字面量，因此截断长度按转义后的字符串计算。
- `format_table` 首列固定为行号列（表头由 `index_header` 指定，默认 `#`），默认填入行索引，可用 `row_names` 覆盖该列的标签。
- `format_table` 的 `align` 还支持 `"center"`（实现中的第三种对齐函数），但测试只覆盖 `"left"` 与 `"right"`。
- 列对齐通过控制表头和数据中内边距的方向实现。
- 输入校验在计算列数之前完成：每一行必须是非 `str` / `bytes` 的 `Iterable`，校验通过后转换为列表；校验失败时抛出 `ConfigurationError`，错误消息分别包含 `"2D list"` 与 `"non-string iterable"` 关键片段。
- 校验只要求"每行可迭代"，不要求各行等长；`max_cols` 取最长行，较短行在 `zip_longest` 阶段以 `fill_value` 补齐。

## 注意事项
- 测试代码位于 `tests/runtime/test_format.py`，对应实现位于 `src/celestialflow/runtime/util_format.py`。
- 同模块的 `cluster_by_value_sorted` 不在本测试文件覆盖范围内。
