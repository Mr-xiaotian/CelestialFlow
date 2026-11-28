# src/celestialflow/runtime/util_format.py

> 📅 Last Updated: 2026/11/26

`runtime/util_format.py` provides general formatting utility functions, including string truncation, table rendering, and clustering by value.

## Main Functions

| Function | Description |
|----------|-------------|
| `format_repr(obj, max_length)` | Safely truncates object string representations, automatically escaping newlines and backslashes |
| `format_table(data, ...)` | Renders 2D data as a text table, supporting `left` / `right` / `center` alignment |
| `cluster_by_value_sorted(input_dict)` | Clusters by value, sorts results by value in ascending order |

## format_repr

```python
def format_repr(obj: Any, max_length: int) -> str: ...
```

Formats an object as a string, automatically escaping newlines and backslashes, and truncating with the `first 2/3 + ... + last 1/3` pattern when too long:

- First does `str(obj)`, then doubles backslashes (`\` → `\\`) and replaces newlines with the two characters `\` + `n`
- When `max_length <= 0` or the length is within the limit, returns the string as-is (no truncation)
- When truncating, `segment_len = max(1, max_length // 3)`, taking the first `2 * segment_len` characters + `...` + the last `segment_len` characters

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

Formats 2D data as a bordered text table. Supports automatic generation of Excel-style column names (A, B, ..., Z, AA, AB...).

### Input Shape Validation

`data` must be organizable into a 2D table: **every row must be a non-string iterable** (`list` / `tuple` / `range`, etc.). The function checks row by row before rendering and raises `ConfigurationError` when either of the following happens:

- A row is a `str` or `bytes` (a string is itself iterable, but it would be expanded character by character as a row, so it is explicitly rejected)
- A row is not iterable at all (for example `int`, `None`)

```python
from celestialflow.runtime.util_errors import ConfigurationError
from celestialflow.runtime.util_format import format_table

format_table(["ab", "cd"])  # ✗ ConfigurationError: the row is a str
format_table([[1, 2], 3])  # ✗ ConfigurationError: row 3 is not iterable
```

After validation passes, each row is copied wholesale with `list(...)` before rendering, so tuple / generator rows passed in are not consumed in place.

> Note: **inconsistent row lengths are not an error**. The function uses the column count of the longest row as the table width and pads the tail of short rows with `fill_value`. The so-called "shape validation" only covers the "every row must be an iterable container" layer.

### Other Rendering Rules

- When `data` is empty (`[]`), the string `"表格数据为空！"` is returned directly without shape validation
- When `column_names` is omitted, names are auto-generated in Excel style; when provided but too short, naming continues from the current length
- When `row_names` is omitted, `0..n-1` is used as the row index; when provided but too short, `range(len(row_names), len(data))` is appended from the current length
- When row and column lengths are inconsistent, `fill_value` is used for padding
- `align` supports `"left"` / `"right"` / `"center"`; unknown values fall back to left alignment
- The first column is always the row-index column, with the header taken from `index_header`

> Side effect: `column_names` and `row_names` are **extended in place** (`list.extend`). If you pass in your own list that is too short, it will be lengthened after the call returns; copy it yourself first if you do not want external changes to be visible.

## cluster_by_value_sorted

```python
def cluster_by_value_sorted(input_dict: dict[str, int]) -> dict[int, list[str]]: ...
```

Clusters by value, with results sorted by value (integer key) in ascending order. Used by `TaskGraph._build_analysis()` to aggregate `{node: level}` into `{level: [node names]}`.

## Usage Examples

```python
from celestialflow.runtime.util_format import (
    format_repr,
    format_table,
)

# format_repr: safe truncation
print(format_repr("hello world", 50))  # hello world
print(format_repr("A" * 100, 30))  # AAAAAAAAAAAAAAAAAAAA...AAAAAAAAAA (20 + 3 + 10)
print(format_repr("a\nb", 50))  # a\nb (the newline is escaped to a literal \n)
print(format_repr("A" * 100, 0))  # no truncation, returns all 100 A's

# format_table: table rendering
data = [
    ["serial", 100, 2.34],
    ["thread", 100, 0.89],
]
table = format_table(
    data=data,
    column_names=["Mode", "Task Count", "Elapsed (s)"],
)
print(table)

# Inconsistent row lengths: short rows are padded with fill_value, no error
ragged = format_table([[1, 2, 3], [4]], fill_value="-")
print(ragged)
```

```python
# Catching row shape errors
from celestialflow.runtime.util_errors import ConfigurationError
from celestialflow.runtime.util_format import format_table

try:
    format_table([["a", "b"], None])
except ConfigurationError as exc:
    print(f"Input is not a 2D table: {exc}")
```

## cluster_by_value_sorted Example

```python
from celestialflow.runtime.util_format import cluster_by_value_sorted

input_dict = {"A": 2, "B": 0, "C": 2, "D": 1}
result = cluster_by_value_sorted(input_dict)
print(result)  # {0: ['B'], 1: ['D'], 2: ['A', 'C']}
```

## Notes

- This file is a `util_*` module, so its symbols are not in the `__all__` of `celestialflow.runtime`; however, `format_table` is re-exported by the package root `celestialflow/__init__.py`, so `from celestialflow import format_table` works directly.
- `format_table` consistently uses `runtime.util_errors.ConfigurationError`; it belongs to the configuration exception family (a subclass of `CelestialFlowError`), which makes it easy to catch together with other framework exceptions.
