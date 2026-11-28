# src/celestialflow/ticker/core_event.py

> 📅 Last Updated: 2026/11/26

`core_event.py` defines `TickEvent`: an **immutable timing snapshot** that `TickClock` constructs on every fire and hands to the root ticker. Tickers read the current tick sequence number and fire time from it.

## TickEvent

```python
@dataclass(frozen=True, slots=True)
class TickEvent:
    seq: int
    fired_at: float
    wall_time: float
```

| Field | Type | Unit | Description |
|------|------|------|------|
| `seq` | `int` | — | Tick sequence number, monotonically increasing from `1`; the filter basis of `Ticker.should_tick()` |
| `fired_at` | `float` | monotonic seconds | Actual fire time |
| `wall_time` | `float` | Unix seconds | Wall-clock time of the actual fire time (`time.time()`) |

## Time Base

```mermaid
flowchart LR
    M["time.monotonic()"] --> F["fired_at<br/>actual fire time"]
    W["time.time()"] --> T["wall_time<br/>wall-clock time"]
    S["seq += 1 inside the clock"] --> E["TickEvent(seq, fired_at, wall_time)"]
    F --> E
    T --> E
```

- `fired_at` is based on `time.monotonic()` and is **not affected by system wall-clock adjustments (NTP, manual time changes)**;
- `wall_time` is only used for external display or for aligning with business time; it does not participate in scheduling calculations and may move backwards;
- Scheduling details such as the scheduled period, scheduled time, and skipped tick count are encapsulated inside `TickClock` and are no longer exposed through `TickEvent`.

## Relationship with `tick_period`

`seq` is the sole filtering basis. When a handler sees `seq=6` with `tick_period=5`, it means 5 base periods (about `5 × TickClock.interval` seconds) have elapsed.

```text
TickClock.interval = 1.0
ticker.tick_period = 5

seq:     1    2    3    4    5    6    7 ...
ticker:  ✅   -    -    -    -    ✅   -  ...
```

## Usage Example

`TickEvent` is usually created by `TickClock`; tests or manual ticker driving can construct it directly:

```python
from celestialflow.ticker import TickEvent

event = TickEvent(seq=6, fired_at=5.05, wall_time=1_700_000_000.0)

print(event.seq)        # 6
print(event.fired_at)   # 5.05
print(event.wall_time)  # 1700000000.0
```

Reading tick information inside a ticker:

```python
from celestialflow.ticker import TickEvent, Ticker


class WallClockMonitor(Ticker):
    tick_period = 10

    def on_tick(self, event: TickEvent) -> None:
        print(f"tick {event.seq}, wall-clock time {event.wall_time:.3f}")
```

## Notes

1. **Immutable**: `frozen=True, slots=True`; tickers cannot modify event fields; compute derived state yourself.
2. **`seq` starts at 1**: the filter formula `(seq - 1) % tick_period == 0` relies on this, and tick 1 always hits.
3. **Not a scheduling diagnostics object**: `TickEvent` only describes "which tick this is and when it fired"; skipped ticks and drift are handled inside the clock and are not exposed here.
4. **`wall_time` may move backwards**: if the host adjusts the system time, `wall_time` may not be monotonic; `seq` and `fired_at` are unaffected.
5. **Multiple clocks are independent**: the `seq` produced by different `TickClock` instances each start from `1`, so they cannot be compared across clocks.
