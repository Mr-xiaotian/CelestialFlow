# src/celestialflow/ticker/core_clock.py

> 📅 最終更新日: 2026/11/26

`core_clock.py` は**拍時計** `TickClock` を定義します。拍ツリー唯一の時間源です。独立したバックグラウンドスレッドで固定の基準周期ごとに `TickEvent` を生成し、ルート ticker（通常は `TickHub`）へ渡し、ルート ticker が層ごとに配信します。

時計は拍ツリーに属しません。時間を生成するだけで、フィルタや配信には関与しません。そのため同一プロセス内に複数の時計が同時に存在でき（例えば複数のタスクグラフがそれぞれ 1 つずつ保持する）、それらの `TickEvent.seq` は互いに独立しています。

## コアオブジェクト

| オブジェクト | 型 | 責務 |
|------|------|------|
| `TickClock` | クラス | バックグラウンドスレッドの時間源。`interval` ごとに拍を生成してルート ticker を駆動 |
| `DEFAULT_TICK_INTERVAL` | モジュール定数 | デフォルトの基準周期 `1.0` 秒。`TaskGraph` / `TaskExecutor` の実行エントリがこれをデフォルトの `interval` として使用 |
| `_JOIN_TIMEOUT` | モジュール定数 | `stop()` がバックグラウンドスレッドの終了を待つ最大秒数。`5.0` 秒 |

## TickClock

```python
class TickClock:
    def __init__(
        self,
        interval: float,
        root: Ticker,
        *,
        name: str = "ticker",
    ) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def is_running(self) -> bool: ...
    def get_interval(self) -> float: ...
    def set_interval(self, interval: float) -> None: ...
```

| パラメータ | 説明 |
|------|------|
| `interval` | 基準周期（秒）。正の数でなければならず、そうでない場合は `ConfigurationError` を送出 |
| `root` | ルート ticker。通常は複数の ticker を含む `TickHub`。単一の `Ticker` でもよい |
| `name` | バックグラウンドデーモンスレッド名。デフォルトは `"ticker"` |

ルート ticker 自身の `should_tick()` もフィルタに参加します。ルート ticker に `tick_period=2` を設定すると、時計は依然として `interval` 秒ごとに `TickEvent` を生成しますが、奇数 `seq` でのみルートの `on_tick()` を呼び出します。

## ライフサイクル

```mermaid
stateDiagram-v2
    [*] --> Created: __init__
    Created --> Running: start()
    Running --> Running: start()（スレッドが生存中のため再作成しない）
    Running --> Stopped: stop()
    Stopped --> Running: start()（新しいスレッドを作成し、seq は 1 から数え直す）
    Stopped --> [*]
```

| メソッド | 挙動 |
|------|------|
| `start()` | `is_running()` が真ならそのまま戻る。そうでなければ `Condition` の保護下で `_stopped=False` にリセットし、`daemon=True` のバックグラウンドスレッドを作成して起動する |
| `stop()` | 未起動ならそのまま戻る。そうでなければ `_stopped=True` にして `notify_all()` を呼び、`join(timeout=5.0)` する。スレッドがまだ生存していれば `RuntimeStateError` を送出し、正常終了後は `_thread` を `None` にする |
| `is_running()` | `_thread is not None and _thread.is_alive()` |
| `get_interval()` | `Condition` の保護下で現在の基準周期を読み取る |
| `set_interval(interval)` | 正の数を検証した後、`Condition` の保護下で周期を更新し `notify_all()` する。次の拍から有効となり、前の拍のアンカーを基準に予定時刻を再計算する |

> `stop()` のタイムアウトで送出される `RuntimeStateError` は `_thread` をクリアしないため、再度 `stop()` を呼び出してリトライできます。ある拍が `on_tick()` で永久にブロックすると、`stop()` はタイムアウトします。

## バックグラウンドループ

```mermaid
sequenceDiagram
    autonumber
    participant Clock as TickClock._run
    participant Cond as Condition
    participant Root as ルート ticker

    Clock->>Clock: seq = 0<br/>prev_fire = time.monotonic()
    loop 各拍
        Clock->>Cond: interval = 現在の周期<br/>next_deadline = prev_fire + interval<br/>wait(timeout)
        Cond-->>Clock: タイムアウト / set_interval / stop で起床
        alt _stopped
            Clock-->>Clock: return、スレッド終了
        end
        Clock->>Clock: interval を再読み取り<br/>time.monotonic() < prev_fire + interval なら continue
        Clock->>Clock: fired = monotonic()<br/>scheduled = prev_fire + interval
        Clock->>Clock: lateness = fired - scheduled<br/>skipped = int(lateness // interval)
        Clock->>Clock: prev_fire = scheduled + skipped * interval<br/>seq += 1
        Clock->>Clock: TickEvent(seq, fired_at, wall_time)
        Clock->>Root: should_tick(event)?
        alt ヒット
            Clock->>Root: on_tick(event)
        else 非ヒット
            Clock->>Clock: 今回の配信をスキップ
        end
    end
```

### スケジューリングセマンティクス

| 挙動 | 説明 |
|------|------|
| **初回の拍は 1 周期遅れる** | `prev_fire` はスレッド起動時に現在の `monotonic()` で初期化されるため、最初の発火は `interval` 秒後になる |
| **予定時刻のアンカリング** | 各拍の目標時刻は `prev_fire + interval` であり、「前の拍の実際の処理終了時刻 + interval」ではない |
| **追い越さない** | 前の拍の処理が周期を超えると `lateness > 0` になる。時計は完全な `interval` 単位で溜まった拍をスキップし、アンカーを次の予定時刻まで進めるだけで、連続して補発しない |
| **1 周期未満** | 今回の拍の実際の発火が少し遅れるだけとして現れる。スケジューリング診断フィールドは `TickEvent` には公開されない |
| **動的な速度調整** | `set_interval()` は待機中のスレッドを起床させる。ループは周期を再読み取りし、新しい予定時刻に達していなければ待機を続ける |
| **インライン実行** | ルート ticker は時計のスレッドで同期的に実行される。遅い ticker は後続の拍を遅延させる |

> `TickEvent` が保持するのは `seq`、`fired_at`、`wall_time` の 3 つのフィールドだけです。スケジューリング内部の `interval`、予定時刻、スキップした拍数はすべて時計内部にカプセル化され、外部には公開されません。

## 例外と停止

ルート ticker が例外を送出した場合：

1. 時計はルートの `handle_exception(exception)` を呼び出す；
2. ルートが `TickHub` の場合、その内部で子 ticker の例外はすでに分離されているため、通常は時計まで例外が伝わりません；
3. `handle_exception()` 自身がさらに送出した場合、時計は `traceback.print_exception(fallback)` でトレースバックを出力し、**実行を継続**します。バックグラウンドスレッドが黙って死んで永久に停止するのを避けるためです。

## 使用例

```python
import time

from celestialflow.ticker import TickClock, TickEvent, TickHub, Ticker


class RecordingTicker(Ticker):
    """ヒットした拍番号を記録する。"""

    def __init__(self) -> None:
        self.hits: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        self.hits.append(event.seq)


ticker = RecordingTicker()
hub = TickHub()
hub.add_ticker(ticker)

clock = TickClock(0.1, hub, name="demo-clock")
clock.start()
try:
    time.sleep(0.35)
finally:
    clock.stop()

print(clock.is_running())  # False
print(ticker.hits)         # おおよそ [1, 2, 3]
```

時計は hub を介さず、単一の ticker を直接駆動することもできます：

```python
from celestialflow.ticker import TickClock, TickEvent, Ticker


class OneShot(Ticker):
    def on_tick(self, event: TickEvent) -> None:
        print("tick", event.seq, event.wall_time)


clock = TickClock(0.1, OneShot())
clock.start()
time.sleep(0.15)
clock.stop()
```

## 注意事項

1. **唯一の時間源**：時計は時間を生成するだけです。フィルタと配信は `Ticker` / `TickHub` が行うため、時計を拍ツリーに入れないでください。
2. **デーモンスレッド**：バックグラウンドスレッドは `daemon=True` のため、メインプログラムの終了をブロックしません。ただし正常な終了処理では明示的に `stop()` を呼ぶべきです。
3. **複数時計は独立**：各時計は自分の `seq` を維持し、互いに影響しません。同一プロセスで複数のタスクグラフの時計を同時に動かせます。
4. **`on_tick` で長時間ブロックしない**：ルート ticker は時計のスレッドで直列実行されるため、ブロックすると後続のすべての拍が遅延します。非同期処理が必要な場合は処理をキューへ書き込み、独立したコンシューマで実行してください。
5. **再起動で番号がリセットされる**：`stop()` の後に `start()` すると新しいスレッドが作成され、`seq` は `1` からやり直しになります。
