# src/celestialflow/ticker/core_event.py

> 📅 最終更新日: 2026/11/26

`core_event.py` は `TickEvent` を定義します。`TickClock` が発火するたびに構築し、ルート ticker へ渡す**不変の時系列スナップショット**です。ticker はこれを介して現在の拍番号と発火時刻を読み取ります。

## TickEvent

```python
@dataclass(frozen=True, slots=True)
class TickEvent:
    seq: int
    fired_at: float
    wall_time: float
```

| フィールド | 型 | 単位 | 説明 |
|------|------|------|------|
| `seq` | `int` | — | 拍番号。`1` から始まり単調増加。`Ticker.should_tick()` のフィルタ基準 |
| `fired_at` | `float` | monotonic 秒 | 実際の発火時刻 |
| `wall_time` | `float` | Unix 秒 | 実際の発火時刻の壁時計時間（`time.time()`） |

## 時間基準

```mermaid
flowchart LR
    M["time.monotonic()"] --> F["fired_at<br/>実際の発火時刻"]
    W["time.time()"] --> T["wall_time<br/>壁時計時刻"]
    S["時計内部で seq += 1"] --> E["TickEvent(seq, fired_at, wall_time)"]
    F --> E
    T --> E
```

- `fired_at` は `time.monotonic()` に基づき、**システムの壁時計調整（NTP、手動の時刻変更）の影響を受けません**；
- `wall_time` は外部表示や業務時刻との整合にのみ使われ、スケジューリング計算には関与せず、巻き戻る可能性があります；
- 予定周期、予定時刻、スキップした拍数などのスケジューリング詳細は `TickClock` 内部にカプセル化され、`TickEvent` を通じて公開されることはありません。

## `tick_period` との関係

`seq` がフィルタの唯一の基準です。ハンドラが `seq=6`、`tick_period=5` を見るとき、すでに 5 基準周期（約 `5 × TickClock.interval` 秒）が経過したことを意味します。

```text
TickClock.interval = 1.0
ticker.tick_period = 5

seq:     1    2    3    4    5    6    7 ...
ticker:  ✅   -    -    -    -    ✅   -  ...
```

## 使用例

`TickEvent` は通常 `TickClock` が生成します。テストや手動で ticker を駆動する場合は直接構築できます：

```python
from celestialflow.ticker import TickEvent

event = TickEvent(seq=6, fired_at=5.05, wall_time=1_700_000_000.0)

print(event.seq)        # 6
print(event.fired_at)   # 5.05
print(event.wall_time)  # 1700000000.0
```

ticker 内で拍情報を読み取る：

```python
from celestialflow.ticker import TickEvent, Ticker


class WallClockMonitor(Ticker):
    tick_period = 10

    def on_tick(self, event: TickEvent) -> None:
        print(f"{event.seq} 拍目、壁時計時刻 {event.wall_time:.3f}")
```

## 注意事項

1. **不変**：`frozen=True, slots=True` のため、ticker はイベントのフィールドを変更できません。派生状態が必要な場合は自前で計算してください。
2. **`seq` は 1 から始まる**：フィルタ式 `(seq - 1) % tick_period == 0` はこれに依存しており、1 拍目は必ずヒットします。
3. **スケジューリング診断用のオブジェクトではない**：`TickEvent` は「何拍目か、いつ発火したか」だけを記述します。拍のスキップとドリフトは時計内部で処理され、ここでは公開されません。
4. **`wall_time` は巻き戻る可能性がある**：ホストマシンがシステム時刻を調整した場合、`wall_time` は単調でなくなる可能性があります。`seq`、`fired_at` は影響を受けません。
5. **複数時計は独立**：異なる `TickClock` が生成する `seq` はそれぞれ `1` から始まり、時計をまたいで比較できません。
