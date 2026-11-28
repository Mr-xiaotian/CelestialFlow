# src/celestialflow/ticker/__init__.py

> 📅 最終更新日: 2026/11/26

`ticker` は CelestialFlow の**時間駆動モジュール**であり、3 つの層で構成されます：

1. **時間ソース**：`TickClock` が独立したバックグラウンドスレッドで固定の基準周期ごとに拍を生成する；
2. **配信層**：`TickHub` が各子 ticker の `tick_period` でフィルタして階層ごとに転送する。hub は自由にネストできる；
3. **リーフハンドラ**：`Ticker` が「何拍ごとに関心を持つか」を宣言し、`on_tick()` を実装する。

イベント駆動の `observer` / `funnel` とは互いに独立しており、使用箇所で必要に応じて組み合わせられます。典型的な用途は `reporter` のレポート経路です。`SnapshotTicker` が拍ごとに状態スナップショットをプッシュし、`InjectionTicker` が 5 拍ごとにリモート注入を 1 回取得します。

## エクスポートシンボル

```python
__all__ = [
    "DEFAULT_TICK_INTERVAL",
    "TickClock",
    "TickEvent",
    "TickHub",
    "Ticker",
]
```

| シンボル | ソース | 説明 |
|------|------|------|
| `DEFAULT_TICK_INTERVAL` | `core_clock.py` | デフォルトの基準周期 `1.0` 秒。グラフ / ノードの実行エントリがこれをデフォルトの `interval` として使用 |
| `TickClock` | `core_clock.py` | 時間ソース。バックグラウンドのデーモンスレッドが基準周期ごとに `TickEvent` を生成し、ルート ticker を駆動 |
| `TickEvent` | `core_event.py` | 1 回の拍の不変な時系列スナップショット（`seq`、`fired_at`、`wall_time`） |
| `TickHub` | `core_hub.py` | 拍の配信センター。それ自体も `Ticker` であり、ネスト可能で、上位の hub に登録することもできる |
| `Ticker` | `core_ticker.py` | タイマーのリーフ。`tick_period` を宣言し、`should_tick()` / `on_tick()` / `start()` / `stop()` / `handle_exception()` を提供 |

> `ensure_tick_period()` は `core_ticker.py` で定義されていますが、パッケージレベルの `__init__.py` からは再エクスポートされていません。必要な場合は `celestialflow.ticker.core_ticker` から直接インポートしてください。

## クラス関係

```mermaid
classDiagram
    class TickEvent {
        +int seq
        +float fired_at
        +float wall_time
    }

    class Ticker {
        +int tick_period
        +should_tick(event) bool
        +set_tick_period(tick_period) None
        +on_tick(event) None
        +start() None
        +stop() None
        +handle_exception(exception) None
    }

    class TickHub {
        +add_ticker(ticker) None
        +remove_ticker(ticker) None
        +find(ticker_type) Ticker
        +on_tick(event) None
    }

    class TickClock {
        +start() None
        +stop() None
        +is_running() bool
        +get_interval() float
        +set_interval(interval) None
    }

    Ticker <|-- TickHub
    TickClock --> Ticker : ルート ticker を駆動
    TickHub o-- Ticker : 子 ticker を保持
    TickClock ..> TickEvent : 拍ごとに生成
    TickHub ..> TickEvent : 転送
```

## 階層構造

```mermaid
flowchart LR
    subgraph Time["時間ソース"]
        C["TickClock<br/>バックグラウンドデーモンスレッド<br/>基準周期 interval"]
    end

    subgraph Dispatch["配信層"]
        H["TickHub<br/>tick_period でフィルタ"]
        H2["ネストした TickHub<br/>さらにスケーリング可能"]
    end

    subgraph Leaves["リーフ ticker"]
        S["SnapshotTicker<br/>tick_period=1"]
        I["InjectionTicker<br/>tick_period=5"]
        C2["カスタム Ticker"]
    end

    C -->|TickEvent| H
    H --> H2
    H --> S
    H --> I
    H2 --> C2
```

`TickClock` は 1 つのルート ticker しか認識せず、ブロードキャストは `TickHub` が担当します。リーフ ticker はルート hub に直接接続することも、任意のネストした hub の下に接続することもでき、木構造の拍配信構造を形成します。

## 拍のスケーリング

すべての ticker は同じ `TickClock` の基準周期を共有しますが、それぞれが `tick_period` で「何拍ごとに実行するか」を宣言します：

```text
実際の周期 = TickClock.interval × ticker.tick_period
```

| `interval` | `tick_period` | 実際の周期 | ヒットする `seq` |
|:----------:|:-------------:|:--------:|:------------:|
| 1.0 秒 | 1 | 1 秒 | 1, 2, 3, 4, … |
| 1.0 秒 | 2 | 2 秒 | 1, 3, 5, 7, … |
| 1.0 秒 | 5 | 5 秒 | 1, 6, 11, 16, … |
| 0.5 秒 | 5 | 2.5 秒 | 1, 6, 11, 16, … |

> フィルタ式は `(seq - 1) % tick_period == 0` であるため、**1 拍目は必ずヒットします**。実行時に `set_tick_period()` で変更すると、位相は `seq == 1` に再固定されます。

## 使用例

以下の例では基準周期 0.1 秒の時計を起動し、2 つの ticker をそれぞれ毎拍、2 拍ごとに実行させます。例は約 0.5 秒で終了します：

```python
import time

from celestialflow.ticker import TickClock, TickEvent, TickHub, Ticker


class CountingTicker(Ticker):
    def __init__(self, name: str, tick_period: int = 1) -> None:
        self.name = name
        self.tick_period = tick_period
        self.hits: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        self.hits.append(event.seq)
        print(f"{self.name}: seq={event.seq}")


hub = TickHub()
every = CountingTicker("every", tick_period=1)
every_other = CountingTicker("every-other", tick_period=2)
hub.add_ticker(every)
hub.add_ticker(every_other)

clock = TickClock(0.1, hub, name="demo-clock")
clock.start()
time.sleep(0.55)
clock.stop()

print("every:", every.hits)
print("every-other:", every_other.hits)
```

想定される出力（実際の拍数はスケジューリングに依存）：

```text
every: seq=1
every-other: seq=1
every: seq=2
every: seq=3
every-other: seq=3
every: seq=4
every: seq=5
every-other: seq=5
every: [1, 2, 3, 4, 5]
every-other: [1, 3, 5]
```

## ファイル説明

| ファイル | 重点内容 |
|------|---------|
| [`core_clock.py`](./core_clock.md) | バックグラウンド時計スレッド、予定時刻のアンカリング、拍のスキップ（追い越しなし）、起動 / 停止セマンティクス |
| [`core_event.py`](./core_event.md) | `TickEvent` の 3 つのフィールドの意味、monotonic と壁時計の違い |
| [`core_hub.py`](./core_hub.md) | 登録 / 登録解除、循環検出、コピーオンライト、ネストと ticker 単位の例外分離 |
| [`core_ticker.py`](./core_ticker.md) | フィルタ式、実行時の速度調整、リソースのライフサイクルフック、例外処理の契約 |

## 注意事項

1. **唯一の時間ソース**：拍を生成するのは `TickClock` だけです。`TickHub` と `Ticker` はどちらもスレッドを保持せず、自行で計時しません。
2. **ネスト可能**：hub は時計のルートにも、別の hub に登録する対象にもなれます。循環参照は拒否されます。
3. **直列実行**：同じ拍内でヒットしたすべての ticker は時計のスレッドで登録順にインライン実行されます。遅い ticker は後続の拍を遅延させるため、非同期に分離する必要がある場合は処理をキューへ書き込んでください。
4. **追い越さない**：処理のタイムアウトで複数の周期を逃した場合、時計は予定アンカーを進めるだけで、溜まった拍を連続して補発しません。
5. **例外分離は 2 層**：ticker の `on_tick()` が例外を送出すると、それ自身の `handle_exception()` に渡されます。さらに送出した場合は所属する hub に渡され、それも失敗した場合に初めて時計がトレースバックを出力して継続します。
6. **パッケージルートから再エクスポート**：`TickClock` / `TickEvent` / `TickHub` / `Ticker` は `celestialflow/__init__.py` からも再エクスポートされており、`from celestialflow import TickClock, Ticker` で直接インポートできます。`DEFAULT_TICK_INTERVAL` は `celestialflow.ticker` からのみエクスポートされます。
