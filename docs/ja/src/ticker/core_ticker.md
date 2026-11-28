# src/celestialflow/ticker/core_ticker.py

> 📅 最終更新日: 2026/11/26

`core_ticker.py` は `Ticker`（拍ツリーの**タイマーリーフ**）と、モジュールレベルの検証関数 `ensure_tick_period()` を定義します。

`Ticker` 自体は拍を生成せず、スレッドも保持しません。時間は [`core_clock.py`](./core_clock.md) の `TickClock` が生成し、[`core_hub.py`](./core_hub.md) の `TickHub` が層ごとに配信します。`Ticker` が宣言するのは次の 2 点だけです：

1. **何拍ごとに関心を持つか**（`tick_period`）；
2. **拍を受け取ったときに何をするか**（`on_tick()`）。

## Ticker

```python
class Ticker:
    tick_period: int = 1

    def should_tick(self, event: TickEvent) -> bool: ...
    def set_tick_period(self, tick_period: int) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def handle_exception(self, exception: Exception) -> None: ...
```

| メンバー | 説明 |
|------|------|
| `tick_period` | クラス属性。デフォルト `1`（毎拍トリガー）。`TickHub` が配信前にこれでフィルタするため、実装側で自行カウントする必要はない |
| `should_tick(event)` | フィルタ式：`(event.seq - 1) % self.tick_period == 0` |
| `set_tick_period(tick_period)` | 新しい拍数を設定する。次の拍から有効。`1` 未満なら `ConfigurationError` を送出 |
| `on_tick(event)` | 拍コールバック。デフォルトは空実装。サブクラスは通常これだけをオーバーライドする |
| `start()` | 本 ticker が保持するリソースを取得して起動する。デフォルトは空実装で、冪等でなければならない |
| `stop()` | 本 ticker が保持するリソースを解放して閉じる。デフォルトは空実装で、冪等でなければならない |
| `handle_exception(exception)` | 拍コールバックが例外を送出したときの処理。デフォルトは `traceback.print_exception()` で標準エラーへ出力 |

### フィルタ式

```text
ヒット条件：(seq - 1) % tick_period == 0
```

| `tick_period` | ヒットする `seq` | 実際の周期（時計の `interval = 1.0`） |
|:-------------:|:------------:|:--------------------------------:|
| 1 | 1, 2, 3, 4, 5, 6, … | 1 秒 |
| 2 | 1, 3, 5, 7, 9, … | 2 秒 |
| 3 | 1, 4, 7, 10, … | 3 秒 |
| 5 | 1, 6, 11, 16, … | 5 秒 |

> 1 拍目は必ずヒットするため、ticker が動作を開始するために余分に 1 周期待つ必要はありません。位相のアンカーは `seq == 1` に固定されています。

### 実行時の速度調整

`TickHub` / `TickClock` は配信前に `tick_period` を再読み取りするため、変更は時計を再起動せずに有効になります：

```python
ticker.set_tick_period(5)   # 次の拍から有効
```

フィルタは引き続き `seq` を基準とするため、変更後は位相が `seq == 1` に再固定されます。例えば `tick_period=3` から `5` に変更すると、以降のヒットは `1, 6, 11, …` となり、現在の番号から累加し続けるわけではありません。

> `tick_period` に直接代入することもできますが、その場合は検証が実行されません。`0` を代入すると、`should_tick()` が剰余のゼロ除算により `ZeroDivisionError` を送出します。常に `set_tick_period()` を使用することを推奨します。

### リソースのライフサイクル

`start()` / `stop()` は**リソースフック**であり、拍の起動 / 停止ではありません：

- `TickHub.start()` は起動時に、登録順で子 ticker の `start()` を呼び出す；
- `TickHub.stop()` は停止時に、登録順の**逆順**で子 ticker の `stop()` を呼び出す；
- HTTP セッションやファイルハンドルなどのリソースが必要な ticker は、これら 2 つをオーバーライドし、冪等性を保証すべき；
- `start()` が失敗した場合に半端な初期化状態を残してはならない。`TickHub` は起動済みの ticker をロールバックして例外を再送出する。

### 例外処理の契約

| シナリオ | 挙動 |
|------|------|
| `on_tick()` が例外を送出（ticker が hub 内） | 所属する `TickHub` が捕捉し、その ticker の `handle_exception()` を呼び出す |
| `on_tick()` が例外を送出（ticker が時計のルート） | `TickClock` が捕捉し、その ticker の `handle_exception()` を呼び出す |
| `handle_exception()` 自身がさらに送出（ticker が hub 内） | 例外は所属する hub の `handle_exception()` に渡ってフォールバック処理 |
| `handle_exception()` 自身がさらに送出（ticker が時計のルート） | `TickClock` がトレースバックを出力して実行を継続し、時計は終了しない |
| デフォルト実装 | `traceback.print_exception(exception)`。配信は終了しない |

例外を出力するのではなく収集したい場合は、`handle_exception()` をオーバーライドします：

```python
from celestialflow.ticker import Ticker


class CollectingTicker(Ticker):
    def __init__(self) -> None:
        self.errors: list[Exception] = []

    def handle_exception(self, exception: Exception) -> None:
        self.errors.append(exception)
```

## ensure_tick_period

```python
def ensure_tick_period(tick_period: int) -> None: ...
```

`tick_period >= 1` を検証し、そうでなければ送出します：

```text
ConfigurationError: tick_period must be a positive integer, got <value>
```

呼び出し元：

- `Ticker.set_tick_period()`：書き込み前に検証；
- `TickHub.add_ticker()`：子 ticker の登録時に検証。

> この関数は本パッケージ内部でのみ使用され、`celestialflow.ticker.__init__` から再エクスポートされていません。カスタムのアセンブリコードでどうしても再利用する場合は `celestialflow.ticker.core_ticker` から直接インポートしてください。

## 使用例

以下の例はバックグラウンドスレッドを起動せず、`should_tick()` と実行時の速度調整を直接検証します：

```python
from celestialflow.ticker import TickEvent, Ticker


class RecordingTicker(Ticker):
    tick_period = 3

    def __init__(self) -> None:
        self.hits: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        self.hits.append(event.seq)


def make_event(seq: int) -> TickEvent:
    return TickEvent(seq=seq, fired_at=float(seq - 1), wall_time=0.0)


ticker = RecordingTicker()
for seq in range(1, 8):
    event = make_event(seq)
    if ticker.should_tick(event):
        ticker.on_tick(event)

print(ticker.hits)  # [1, 4, 7]

ticker.set_tick_period(2)
print([seq for seq in range(1, 7) if ticker.should_tick(make_event(seq))])
# [1, 3, 5]
```

リソースフックをオーバーライドして外部接続を管理する：

```python
from celestialflow.ticker import TickEvent, Ticker


class SessionTicker(Ticker):
    def __init__(self) -> None:
        self._session = None

    def start(self) -> None:
        if self._session is None:
            self._session = object()  # 実際の接続に置き換える

    def stop(self) -> None:
        self._session = None

    def on_tick(self, event: TickEvent) -> None:
        if self._session is not None:
            ...
```

## 注意事項

1. **ticker は時間を生成しない**：頻度とコールバックを宣言するだけです。初回トリガーや拍のスキップなどのスケジューリング動作は `TickClock` が担当します。
2. **tick_period は拍数であり秒数ではない**：実際の秒数 = `TickClock.interval × tick_period`。
3. **速度調整は即時有効**：配信経路が毎拍属性を再読み取りするため、時計の再起動は不要です。
4. **例外は飲み込まない**：デフォルトは出力のみです。レポートや統計が必要な場合は `handle_exception()` をオーバーライドし、そのコールバック自身が再度例外を送出しないよう注意してください。
5. **基底クラスのコールバックはすべて空実装**：`Ticker` を継承したら通常は `on_tick()` をオーバーライドするだけで十分です。リソースがある場合は `start()` / `stop()` もオーバーライドしてください。
