# src/celestialflow/ticker/core_clock.py

> 📅 Last Updated: 2026/11/26

`core_clock.py` defines the **tick clock** `TickClock`: the single time source of the tick tree. It produces `TickEvent` at a fixed base interval in a dedicated background thread and hands them to the root ticker (usually a `TickHub`), which then dispatches them layer by layer.

The clock is not part of the tick tree: it only produces time and does not participate in filtering or dispatching; therefore multiple clocks can coexist in the same process (for example, several task graphs each holding one), and their `TickEvent.seq` values are independent of each other.

## Core Objects

| Object | Type | Responsibility |
|------|------|------|
| `TickClock` | Class | Background-thread time source; produces ticks at `interval` and drives the root ticker |
| `DEFAULT_TICK_INTERVAL` | Module constant | Default base interval, `1.0` seconds; the run entries of `TaskGraph` / `TaskExecutor` use it as the default `interval` |
| `_JOIN_TIMEOUT` | Module constant | Maximum seconds `stop()` waits for the background thread to exit, `5.0` seconds |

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

| Parameter | Description |
|------|------|
| `interval` | Base interval in seconds, must be positive, otherwise `ConfigurationError` is raised |
| `root` | Root ticker, usually a `TickHub` containing several tickers; it can also be a single `Ticker` |
| `name` | Background daemon thread name, default `"ticker"` |

The root ticker's own `should_tick()` also participates in filtering: if the root ticker has `tick_period=2`, the clock still produces one `TickEvent` every `interval` seconds but only calls the root's `on_tick()` on odd `seq` values.

## Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Created: __init__
    Created --> Running: start()
    Running --> Running: start() (thread already alive, no duplicate creation)
    Running --> Stopped: stop()
    Stopped --> Running: start() (creates a new thread, seq restarts from 1)
    Stopped --> [*]
```

| Method | Behavior |
|------|------|
| `start()` | Returns immediately if `is_running()` is true; otherwise resets `_stopped=False` under the protection of a `Condition`, then creates and starts a `daemon=True` background thread |
| `stop()` | Returns immediately if never started; otherwise sets `_stopped=True` and calls `notify_all()`, then `join(timeout=5.0)`; if the thread is still alive it raises `RuntimeStateError`; after a normal exit it sets `_thread` to `None` |
| `is_running()` | `_thread is not None and _thread.is_alive()` |
| `get_interval()` | Reads the current base interval under the protection of the `Condition` |
| `set_interval(interval)` | Validates that it is positive, then updates the interval under the protection of the `Condition` and calls `notify_all()`; it takes effect from the next tick and recomputes the scheduled time relative to the previous tick's anchor |

> A `RuntimeStateError` raised by a `stop()` timeout does not clear `_thread`, so `stop()` can be called again to retry. If some tick blocks forever in `on_tick()`, `stop()` will time out.

## Background Loop

```mermaid
sequenceDiagram
    autonumber
    participant Clock as TickClock._run
    participant Cond as Condition
    participant Root as root ticker

    Clock->>Clock: seq = 0<br/>prev_fire = time.monotonic()
    loop every tick
        Clock->>Cond: interval = current period<br/>next_deadline = prev_fire + interval<br/>wait(timeout)
        Cond-->>Clock: timeout / set_interval / stop wake-up
        alt _stopped
            Clock-->>Clock: return, thread ends
        end
        Clock->>Clock: re-read interval<br/>continue if time.monotonic() < prev_fire + interval
        Clock->>Clock: fired = monotonic()<br/>scheduled = prev_fire + interval
        Clock->>Clock: lateness = fired - scheduled<br/>skipped = int(lateness // interval)
        Clock->>Clock: prev_fire = scheduled + skipped * interval<br/>seq += 1
        Clock->>Clock: TickEvent(seq, fired_at, wall_time)
        Clock->>Root: should_tick(event)?
        alt hit
            Clock->>Root: on_tick(event)
        else miss
            Clock->>Clock: skip this dispatch
        end
    end
```

### Scheduling Semantics

| Behavior | Description |
|------|------|
| **The first tick is delayed by one period** | `prev_fire` is initialized to the current `monotonic()` when the thread starts, so the first fire happens `interval` seconds later |
| **Scheduled-time anchoring** | The target time of each tick is `prev_fire + interval`, not "actual end time of the previous tick + interval" |
| **No catch-up** | If the previous tick's processing took longer than one period, `lateness > 0`; the clock skips the backlog in whole `interval` steps and only advances the anchor to the next scheduled time, never back-filling in bursts |
| **Delay shorter than one period** | It only shows up as this tick firing slightly late; scheduling diagnostics are not exposed through `TickEvent` |
| **Dynamic speed adjustment** | `set_interval()` wakes the waiting thread; the loop re-reads the period and keeps waiting if the new scheduled time has not been reached |
| **Inline execution** | The root ticker runs synchronously in the clock thread; a slow ticker delays subsequent ticks |

> `TickEvent` keeps only the three fields `seq`, `fired_at`, and `wall_time`; the internal `interval`, scheduled time, and skipped tick count are all encapsulated inside the clock and are not exposed.

## Exceptions and Stopping

When the root ticker raises an exception:

1. The clock calls the root's `handle_exception(exception)`;
2. If the root is a `TickHub`, its own logic has already isolated sub-ticker exceptions, so exceptions usually do not reach the clock;
3. If `handle_exception()` itself raises again, the clock prints the traceback with `traceback.print_exception(fallback)` and **keeps running**, preventing the background thread from dying silently and stalling forever.

## Usage Example

```python
import time

from celestialflow.ticker import TickClock, TickEvent, TickHub, Ticker


class RecordingTicker(Ticker):
    """Records the sequence numbers of ticks it hits."""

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
print(ticker.hits)         # about [1, 2, 3]
```

The clock can also bypass the hub and drive a single ticker directly:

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

## Notes

1. **Single time source**: the clock only produces time; filtering and dispatching are done by `Ticker` / `TickHub`, so do not put the clock into the tick tree.
2. **Daemon thread**: the background thread is `daemon=True` and does not block main-program exit; normal finalization should still call `stop()` explicitly.
3. **Multiple clocks are independent**: each clock maintains its own `seq` without affecting others; multiple task-graph clocks can run in the same process simultaneously.
4. **Do not block for long inside `on_tick`**: the root ticker runs serially in the clock thread, so blocking delays all subsequent ticks; when asynchronous processing is needed, write the work into a queue and let an independent consumer handle it.
5. **Restarting resets the sequence**: calling `start()` again after `stop()` creates a new thread and `seq` starts over from `1`.
