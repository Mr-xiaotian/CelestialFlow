# src/celestialflow/runtime/util_format.py

> 📅 最終更新日: 2026/11/26

`runtime/util_format.py` は汎用フォーマットユーティリティ関数を提供し、文字列の切り詰め、テーブルレンダリング、値クラスタリングなどの機能を含みます。

## 主要関数

| 関数 | 説明 |
|------|------|
| `format_repr(obj, max_length)` | オブジェクトの文字列を安全に切り詰め、改行とバックスラッシュを自動的にエスケープ |
| `format_table(data, ...)` | 二次元データをテキストテーブルにレンダリング。`left` / `right` / `center` の配置をサポート |
| `cluster_by_value_sorted(input_dict)` | 値ごとにクラスタリングし、value の昇順でソート |

## format_repr

```python
def format_repr(obj: Any, max_length: int) -> str: ...
```

オブジェクトを文字列にフォーマットし、改行とバックスラッシュを自動的にエスケープします。長すぎる場合は `先頭 2/3 + ... + 末尾 1/3` の形で切り詰めます：

- まず `str(obj)` を実行し、次にバックスラッシュを二重化（`\` → `\\`）し、改行を 2 文字の `\` + `n` に置換します
- `max_length <= 0` または長さが上限を超えていない場合はそのまま返します（切り詰めなし）
- 切り詰める場合、`segment_len = max(1, max_length // 3)` とし、先頭 `2 * segment_len` 文字 + `...` + 末尾 `segment_len` 文字を取得します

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

二次元データをボーダー付きテキストテーブルにフォーマットします。Excel 形式の列名（A, B, ..., Z, AA, AB...）の自動生成に対応します。

### 入力次元の検証

`data` は二次元テーブルとして構成できなければなりません。**各行は文字列以外のイテラブル**（`list` / `tuple` / `range` など）である必要があります。関数はレンダリング前に各行を検査し、次のいずれかに該当すると `ConfigurationError` を送出します：

- ある行が `str` または `bytes`（文字列自体はイテラブルだが、行内の文字が 1 文字ずつ展開されてしまうため明示的に拒否）
- ある行がそもそもイテラブルでない（`int`、`None` など）

```python
from celestialflow.runtime.util_errors import ConfigurationError
from celestialflow.runtime.util_format import format_table

format_table(["ab", "cd"])  # ✗ ConfigurationError：行が str
format_table([[1, 2], 3])  # ✗ ConfigurationError：行 3 がイテラブルでない
```

検証を通過した後、各行は全体を `list(...)` でコピーしてからレンダリングに使用されます。そのため、渡したタプル / ジェネレータの行がその場で消費されることはありません。

> 注意：**行ごとの長さが不一致でもエラーにはなりません**。関数は最も長い行の列数をテーブル幅とし、短い行の末尾を `fill_value` で埋めます。いわゆる「次元検証」は「各行がイテラブルなコンテナでなければならない」という層だけを対象とします。

### その他のレンダリング規則

- `data` が空（`[]`）の場合は文字列 `"表格数据为空！"` を直接返し、次元検証には入りません
- `column_names` が省略された場合は Excel 形式で自動生成します；渡されたが数が不足している場合は現在の長さから名前を補います
- `row_names` が省略された場合は `0..n-1` を行番号として使用します；渡されたが数が不足している場合は現在の長さから `range(len(row_names), len(data))` を補います
- 行と列の長さが一致しない場合は `fill_value` で埋めます
- `align` は `"left"` / `"right"` / `"center"` をサポートし、未知の値は左揃えにフォールバックします
- 先頭列は行番号列に固定され、見出しは `index_header` を使用します

> 副作用：`column_names` と `row_names` は**その場で拡張**（`list.extend`）されます。呼び出し側自身のリストを渡し、その長さが不足していた場合、呼び出しから戻った後にそれらのリストは長くなっています。外部から変更が見えないようにしたい場合は、事前に自分でコピーしてください。

## cluster_by_value_sorted

```python
def cluster_by_value_sorted(input_dict: dict[str, int]) -> dict[int, list[str]]: ...
```

値ごとにクラスタリングし、結果を value（整数キー）の昇順でソートします。`TaskGraph._build_analysis()` が `{ノード: 階層}` を `{階層: [ノード名]}` に集約するために使用されます。

## 使用例

```python
from celestialflow.runtime.util_format import (
    format_repr,
    format_table,
)

# format_repr: 安全な切り詰め
print(format_repr("hello world", 50))  # hello world
print(format_repr("A" * 100, 30))  # AAAAAAAAAAAAAAAAAAAA...AAAAAAAAAA（20 + 3 + 10）
print(format_repr("a\nb", 50))  # a\nb（改行はリテラル \n にエスケープされる）
print(format_repr("A" * 100, 0))  # 切り詰めなし。完全な 100 個の A を返す

# format_table: テーブルレンダリング
data = [
    ["serial", 100, 2.34],
    ["thread", 100, 0.89],
]
table = format_table(
    data=data,
    column_names=["モード", "タスク数", "時間(s)"],
)
print(table)

# 行の長さが不一致：短い行は fill_value で埋められ、エラーにはならない
ragged = format_table([[1, 2, 3], [4]], fill_value="-")
print(ragged)
```

```python
# 行次元のエラーを捕捉する
from celestialflow.runtime.util_errors import ConfigurationError
from celestialflow.runtime.util_format import format_table

try:
    format_table([["a", "b"], None])
except ConfigurationError as exc:
    print(f"入力が二次元テーブルではありません: {exc}")
```

## cluster_by_value_sorted の例

```python
from celestialflow.runtime.util_format import cluster_by_value_sorted

input_dict = {"A": 2, "B": 0, "C": 2, "D": 1}
result = cluster_by_value_sorted(input_dict)
print(result)  # {0: ['B'], 1: ['D'], 2: ['A', 'C']}
```

## 注意事項

- 本ファイルは `util_*` モジュールであり、シンボルは `celestialflow.runtime` の `__all__` に含まれていません。ただし `format_table` はパッケージルート `celestialflow/__init__.py` から再エクスポートされており、`from celestialflow import format_table` で直接使用できます。
- `format_table` のエラーは統一して `runtime.util_errors.ConfigurationError` を使用します。設定系の例外（`CelestialFlowError` のサブクラス）であるため、フレームワークの他の例外とまとめて捕捉できます。
