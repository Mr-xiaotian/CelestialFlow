# src/celestialflow/ticker/core_hub.py

> 📅 最終更新日: 2026/11/26

`core_hub.py` は `TickHub` を定義します。拍の**配信センター**です。それ自体が `Ticker` を継承しているため、上位の hub に登録して（より広い範囲の拍に接続して）も、下位の hub を取り込んでも使用できます。各拍は各子 ticker 自身の `tick_period` でフィルタして転送されます。

`TickHub` は時計を保持せず、拍も生成しません。時間は [`core_clock.py`](./core_clock.md) の `TickClock` が提供し、アセンブリ層で拍ツリー全体のルートを駆動します。したがって hub はルートと枝の間で自由にネストでき、唯一の時間源は時計だけです。

## TickHub

```python
class TickHub(Ticker):
    def __init__(self) -> None: ...
    def add_ticker(self, ticker: Ticker) -> None: ...
    def remove_ticker(self, ticker: Ticker) -> None: ...
    def __contains__(self, ticker: object) -> bool: ...
    def find[T: Ticker](self, ticker_type: type[T]) -> T | None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
```

| メンバー | 説明 |
|------|------|
| `_tickers` | 現在の子 ticker のタプル。コピーオンライト |
| `_write_lock` | 書き込み経路の相互排他ロック |
| `_started` | 本 hub が起動済みかどうか |
| `add_ticker(ticker)` | `tick_period` と循環参照を検証してから追加する。実行時に追加すると、そのリソースを即座に起動する |
| `remove_ticker(ticker)` | ticker を登録解除する。実行時に登録解除すると、そのリソースを即座に解放する |
| `__contains__(ticker)` | 本 hub に**直接**登録されているかどうかを判定する。下位 hub を再帰的に検査しない |
| `find(ticker_type)` | 「本層を優先し、次に下位 hub を再帰的に探索する」順序で指定型の ticker を探す |
| `on_tick(event)` | 登録順に、ヒットした拍を子 ticker へ転送する |

### 登録と登録解除

`add_ticker()` は次の順に実行します：

1. `ensure_tick_period(ticker.tick_period)`：`tick_period` は `>= 1` でなければならない；
2. `_reject_cycle(ticker)`：hub の循環参照を形成する登録を拒否する；
3. `_write_lock` の保護下で登録済みかどうかを確認し、`_started` を読み取る；
4. 本 hub が起動済みの場合、先に `ticker.start()` を呼んでから公開する。これにより実行時に追加された ticker が最初の拍を受けた時点で準備済みになる；
5. `_write_lock` の保護下で `(*self._tickers, ticker)` によりタプルを丸ごと置き換える。

`remove_ticker()` はロック内で存在を確認して削除し、本 hub が起動済みであれば続けて `ticker.stop()` を呼び出します。

> 同じインスタンスを重複登録すると `ConfigurationError("ticker is already registered")`、未登録の ticker を登録解除すると `ConfigurationError("ticker is not registered")` を送出します。検証は `is`、すなわち同一オブジェクトかどうかで行います。

### 循環検出

`_reject_cycle()` は**ネストした `TickHub`** のみを下方向に探索します：

- `ticker is self` → `ConfigurationError("cannot register a TickHub into itself")`；
- `ticker` が `TickHub` でない場合はそのまま通過（通常の ticker は他の hub を保持しないため、循環を形成できない）；
- それ以外の場合はスタックで DFS を行い、その hub 内部のすべてのネストした hub を走査する。`self` に遭遇したら
  `ConfigurationError("cyclic TickHub registration detected: ...")` を送出する。

これにより、A → B → A の hub の循環が配信時に無限再帰するのを防ぎます。

### コピーオンライト

```mermaid
flowchart LR
    subgraph Writer["書き込み経路 add_ticker / remove_ticker"]
        W1["ensure_tick_period"] --> W2["_reject_cycle"] --> W3["_write_lock を取得"]
        W3 --> W4["_tickers = 新しいタプル<br/>参照を丸ごと置き換え"]
    end

    subgraph Reader["読み取り経路 on_tick / find / __contains__"]
        R1["_snapshot()<br/>現在のタプルをそのまま返す"] --> R2["不変タプルを走査"]
    end

    W4 -.->|新しいタプル| R1
```

- タプルは不変であり、書き込み側は参照を丸ごと置き換える；
- 読み取り経路 `_snapshot()` はロックもコピーもしない；
- そのため配信中の ticker 追加 / 削除は現在のイテレーションを壊さず、イテレーション側は常にいずれかの完全なバージョンを見ます。

### 照会

`find(ticker_type)` はまず**本層**に直接登録された ticker を登録順に探し、ヒットしたら即座に返します。ヒットしない場合は登録順にネストした hub へ再帰的に入ります。したがって呼び出し側に近い登録ほど優先されます。マッチングには `isinstance` を使用するため、サブクラスのインスタンスもヒットします。

```python
hub = TickHub()
hub.add_ticker(metrics_ticker)      # カスタム Ticker サブクラス
found = hub.find(MetricsTicker)     # metrics_ticker を返す；見つからない場合は None
```

### ライフサイクル

| メソッド | 挙動 |
|------|------|
| `start()` | 冪等。ある ticker の `start()` が例外を送出した場合、起動済みの ticker を逆順でロールバックし（`stop()` の例外は抑制）、`_started=False` に戻してから元の例外を再送出する。まだ起動していない ticker は処理しない |
| `stop()` | 冪等。登録順の**逆順**で全 ticker を停止する。単一の `stop()` の例外は他の ticker の回収を中断せず、すべて処理した後に例外が存在すれば `ExceptionGroup("failed to stop tickers", ...)` に集約して送出する |

> `start()` は先に `_started` を `True` にしてから 1 つずつ起動するため、起動処理中に `add_ticker()` で追加された ticker も即座に起動されます。起動に失敗した場合は `_started` が `False` にロールバックされます。

### 配信と例外分離

```mermaid
flowchart TD
    A["on_tick(event)"] --> B["snapshot = _snapshot()"]
    B --> C{"まだ ticker がある?"}
    C -->|はい| D{"ticker.should_tick(event)?"}
    D -->|いいえ| C
    D -->|はい| E["try: ticker.on_tick(event)"]
    E -->|正常| C
    E -->|例外送出| F["ticker.handle_exception(exception)"]
    F -->|正常| C
    F -->|さらに例外送出| G["self.handle_exception(fallback)"]
    G -->|正常| C
    G -->|さらに例外送出| H["例外は親 hub / 時計へ伝播"]
    C -->|いいえ| I["終了"]
```

| シナリオ | 結果 |
|------|------|
| ある子 ticker の `on_tick()` が例外を送出 | その ticker 自身の `handle_exception()` を呼び出し、他の ticker は継続 |
| その ticker の `handle_exception()` も例外を送出 | **本 hub** の `handle_exception()` でフォールバック処理 |
| 本 hub の `handle_exception()` も例外を送出 | 例外が `TickHub.on_tick()` から脱出し、親 hub または `TickClock` が引き続きフォールバック処理 |
| `TickHub` が別の hub にネストされている | 親 hub が捕捉し、本 hub の `handle_exception()` でフォールバック処理 |

### ネストと全体スケーリング

`TickHub` は `Ticker.tick_period`（デフォルト `1`）を継承します。親は子 hub の `on_tick()` を呼ぶ前にも同様に `should_tick()` を実行するため、子 hub に `tick_period` を設定すると**そのサブツリー全体のトリガー頻度を下げる**ことができます：

```text
TickClock(interval=1.0)
└── root Hub (tick_period=1)
    ├── ticker A (tick_period=1)   → 1 秒
    └── sub Hub (tick_period=5)     → 5 秒ごとに 1 回入る
        ├── ticker B (tick_period=1) → 実際は 5 秒
        └── ticker C (tick_period=2) → 実際は 10 秒
```

## 使用例

以下の例では `on_tick()` を直接呼び出し、`tick_period` によるフィルタとネストした hub の挙動を検証します：

```python
from celestialflow.ticker import TickEvent, TickHub, Ticker


class Collector(Ticker):
    def __init__(self, name: str, tick_period: int = 1) -> None:
        self.name = name
        self.tick_period = tick_period
        self.hits: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        self.hits.append(event.seq)


def make_event(seq: int) -> TickEvent:
    return TickEvent(seq=seq, fired_at=float(seq - 1), wall_time=0.0)


every = Collector("every", tick_period=1)
every_other = Collector("every-other", tick_period=2)

root = TickHub()
root.add_ticker(every)
root.add_ticker(every_other)

for seq in range(1, 7):
    root.on_tick(make_event(seq))

print(every.hits)        # [1, 2, 3, 4, 5, 6]
print(every_other.hits)  # [1, 3, 5]
```

ネストした hub と `find()`：

```python
from celestialflow.ticker import TickEvent, TickHub, Ticker


class Leaf(Ticker):
    def on_tick(self, event: TickEvent) -> None:
        print("leaf", event.seq)


leaf = Leaf()
sub = TickHub()
sub.add_ticker(leaf)

root = TickHub()
root.add_ticker(sub)

root.on_tick(TickEvent(seq=1, fired_at=0.0, wall_time=0.0))  # leaf 1
print(root.find(Leaf) is leaf)  # True
print(sub in root)              # True
```

循環参照は拒否されます：

```python
from celestialflow.runtime.util_errors import ConfigurationError
from celestialflow.ticker import TickHub

outer = TickHub()
inner = TickHub()
outer.add_ticker(inner)

try:
    inner.add_ticker(outer)
except ConfigurationError as exc:
    print(exc)
# cyclic TickHub registration detected: ...
```

## 注意事項

1. **登録順が実行順**：同じ拍内でヒットした ticker は `add_ticker()` の順に直列実行されます。
2. **例外は他の ticker を中断させない**：単一の ticker の `on_tick()` の失敗はそれ自身にのみ影響します。フォールバックが失敗した場合にのみ本層から脱出します。
3. **`handle_exception()` は再度送出してはならない**：それ自身が例外を送出すると現在の hub から脱出します。親 / 時計にもフォールバック層はありますが、現在の拍の残りの ticker への配信は失われます。
4. **循環検出は hub のみを見る**：通常の ticker が内部で hub 参照を保持していても検出されません。カスタム ticker で親 hub を逆方向に駆動することは避けてください。
5. **コピーオンライトは読み取り多用・書き込み少量に適する**：実行時に頻繁に追加 / 削除すると新しいタプルが生成されますが、進行中の読み取りをブロックしません。
6. **`find()` は最初のマッチのみを返す**：本層はネスト層より優先されます。すべてのマッチが必要な場合は `_snapshot()` を自前で走査するか、層ごとに探索してください。
