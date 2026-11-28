# tests/runtime/test_format.py

> 📅 Last Updated: 2026/11/26

## Purpose
Validates the `format_repr` and `format_table` formatting functions in `celestialflow.runtime.util_format`, ensuring correctness of string truncation representation and table rendering output, as well as the rejection behavior of table input dimension validation.

## Core Test Objects
- `format_repr`: Truncates overly long strings using the "first 2/3 + ... + last 1/3" rule, and escapes special characters.
- `format_table`: Renders 2D data as a bordered ASCII table, with support for custom row/column names, fill values, and alignment; invalid table input raises `ConfigurationError`.
- `ConfigurationError`: The custom configuration exception uniformly raised for non-2D table data such as one-dimensional input or string rows.

## Test Coverage Matrix

| Test Class | Case Count | Coverage Goal |
|--------|--------|---------|
| `TestUtilFormat` | 11 | `format_repr` (no truncation / truncation / boundary / escaping); `format_table` (empty data / basic / custom names / fill values / alignment / one-dimensional data rejection / string row rejection) |

## Key Test Scenarios

### `format_repr` — String Truncation Representation
1. **No truncation**: Short text is returned as-is; no processing when the length does not exceed the truncation threshold.
2. **Truncation**: Overly long text is truncated using the first 2/3 + `...` + last 1/3 rule; in this case with `max_len=30` the result is 33 characters (`20 + 3 + 10`).
3. **Boundary**: The first/last characters are correctly preserved at the minimum truncation length (`max_len=3`).
4. **Escaping**: Special characters (`\n`, `\`, etc.) are correctly escaped into visible form.

### `format_table` — Table Rendering
1. **Empty data**: An empty list returns the prompt `"表格数据为空！"` ("Table data is empty!").
2. **Basic table**: 2D data is automatically rendered as a numbered table with default column names A, B, C, ...
3. **Custom names**: Supports `row_names` and `column_names` parameters to customize row/column labels.
4. **Fill values**: When row lengths are inconsistent, `fill_value` is used to pad missing cells.
5. **Alignment**: Supports `align="left"` and `align="right"` to control column alignment.
6. **Reject one-dimensional data** (`test_format_table_rejects_one_dimensional_data`): In `format_table([1, 2, 3])` each element is an integer rather than an iterable row, so `ConfigurationError` should be raised with a message matching `"2D list"`.
7. **Reject string rows** (`test_format_table_rejects_string_rows`): String rows in `format_table(["ab", "cd"])` must not be split into a character table; `ConfigurationError` should be raised with a message matching `"non-string iterable"`.

## Test Focus and Key Assertions
- **Format contract**: For the normal path, the complete output string of each formatting function is compared directly rather than only checking fragments, ensuring that borders, column widths, inner padding, and alignment direction never drift.
- **Truncation boundary**: When `max_length <= 0` or the text is not overly long, it is returned as-is; the truncated result length does not exceed `max_length + 3` (33 when `max_length=30`).
- **Escaping order**: Backslashes and newlines are escaped first and then truncated; assertions compare the escaped literals.
- **Input dimension validation**: An empty list goes down the "table data is empty" branch; one-dimensional data and string rows are rejected before rendering and uniformly raise `ConfigurationError`, avoiding mistaking scalars/characters for 2D tables.
- **Irregular rows are still allowed**: Inconsistent row lengths are not an error but are padded with `fill_value` (see `test_format_table_fill_value`), so there is no "dimension mismatch error" case in the tests.

## How to Run

```bash
# Run all
uv run pytest tests/runtime/test_format.py -v

# Run format_repr tests only
uv run pytest tests/runtime/test_format.py -k "repr" -v

# Run format_table tests only
uv run pytest tests/runtime/test_format.py -k "table" -v
```

## Performance Reference

| Test | Duration |
|------|----------|
| `TestUtilFormat` | < 0.1s (pure string operations) |

## Important Details
- The `format_repr` truncation algorithm is: `segment_len = max(1, max_length // 3)`, taking the first `2 * segment_len` characters, `...`, and the last `segment_len` characters; when `max_length <= 0` or the text is not overly long, it is returned as-is.
- Escaping is performed before truncation: backslashes and newlines become the literals `\\` and `\n` respectively, so the truncation length is computed on the escaped string.
- In `format_table`, the first column is fixed as the row-number column (its header is given by `index_header`, defaulting to `#`) and defaults to the row index, with `row_names` available to override the labels of that column.
- `format_table`'s `align` also supports `"center"` (the third alignment function in the implementation), but the tests only cover `"left"` and `"right"`.
- Column alignment is implemented by controlling the direction of inner padding in the header and data.
- Input validation completes before the column count is computed: every row must be an `Iterable` that is not `str` / `bytes`, and is converted to a list once validation passes; on failure `ConfigurationError` is raised with messages containing the `"2D list"` and `"non-string iterable"` fragments respectively.
- Validation only requires that "each row is iterable", not that all rows have equal length; `max_cols` takes the longest row, and shorter rows are padded with `fill_value` during `zip_longest`.

## Notes
- The test code is located at `tests/runtime/test_format.py`, and the corresponding implementation is at `src/celestialflow/runtime/util_format.py`.
- `cluster_by_value_sorted` in the same module is outside the scope of this test file.
