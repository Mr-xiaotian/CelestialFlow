# src/celestialflow/ticker/core_ticker.py

> 📅 Last Updated: 2026/11/26

`core_ticker.py` defines `Ticker`: the **timer leaf** of the tick tree, plus the module-level validation function `ensure_tick_period()`.

`Ticker` itself produces no ticks and holds no thread. Time is produced by `TickClock` in [`core_clock.py`](./core_clock.py) and dispatched layer by layer through `TickHub` in [`core_hub.py`](./core_hub.py). `Ticker` only declares two things:

1. **how many ticks apart it cares** (`tick_period`);
2. **what to do when a tick arrives** (`on_tick()`).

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

| Member | Description |
|------|------|
| `tick_period` | Class attribute, default `1` (fires every tick). `TickHub` filters by it before dispatch, so implementers do not need to count ticks themselves |
| `should_tick(event)` | Filter formula: `(event.seq - 1) % self.tick_period == 0` |
| `set_tick_period(tick_period)` | Sets a new tick count, effective from the next tick; raises `ConfigurationError` when it is less than `1` |
| `on_tick(event)` | Tick callback, empty by default; subclasses usually override only this |
| `start()` | Acquires and starts the resources held by this ticker; empty by default, must be idempotent |
| `stop()` | Releases and closes the resources held by this ticker; empty by default, must be idempotent |
| `handle_exception(exception)` | Handling when the tick callback raises; by default `traceback.print_exception()` prints to standard error |

### Filter Formula

```text
hit condition: (seq - 1) % tick_period == 0
```

| `tick_period` | Hit `seq` | Actual Period (clock `interval = 1.0`) |
|:-------------:|:------------:|:--------------------------------:|
| 1 | 1, 2, 3, 4, 5, 6, … | 1 second |
| 2 | 1, 3, 5, 7, 9, … | 2 seconds |
| 3 | 1, 4, 7, 10, … | 3 seconds |
| 5 | 1, 6, 11, 16, … | 5 seconds |

> Tick 1 always hits, so a ticker does not need to wait an extra full period before starting to work; the phase anchor is fixed at `seq == 1`.

### Runtime Speed Adjustment

`TickHub` / `TickClock` re-read `tick_period` before dispatch, so a change takes effect without restarting the clock:

```python
ticker.set_tick_period(5)   # effective from the next tick
```

Because filtering is still based on `seq`, the phase is re-anchored to `seq == 1` after the change. For example, changing from `tick_period=3` to `5` makes subsequent hits `1, 6, 11, …` rather than continuing to accumulate from the current sequence number.

> You can also assign to `tick_period` directly, but that bypasses validation; if you assign `0`, `should_tick()` raises `ZeroDivisionError` because of the modulo operation. Always prefer `set_tick_period()`.

### Resource Lifecycle

`start()` / `stop()` are **resource hooks**, not tick start/stop:

- `TickHub.start()` calls sub-tickers' `start()` in registration order when starting;
- `TickHub.stop()` calls sub-tickers' `stop()` in **reverse** registration order when stopping;
- Tickers that need resources such as HTTP sessions or file handles should override these two methods and guarantee idempotency;
- If `start()` fails, no half-initialized state should remain; `TickHub` rolls back the already-started tickers and re-raises the exception.

### Exception Handling Contract

| Scenario | Behavior |
|------|------|
| `on_tick()` raises (ticker inside a hub) | Caught by the owning `TickHub`, which calls that ticker's `handle_exception()` |
| `on_tick()` raises (ticker is the clock root) | Caught by `TickClock`, which calls that ticker's `handle_exception()` |
| `handle_exception()` itself raises again (ticker inside a hub) | The exception is handed to the owning hub's `handle_exception()` as the fallback |
| `handle_exception()` itself raises again (ticker is the clock root) | `TickClock` prints a traceback and keeps running; the clock is not terminated |
| Default implementation | `traceback.print_exception(exception)`, does not terminate dispatch |

To collect exceptions instead of printing them, simply override `handle_exception()`:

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

Validates `tick_period >= 1`, otherwise raises:

```text
ConfigurationError: tick_period must be a positive integer, got <value>
```

Callers:

- `Ticker.set_tick_period()`: validates before writing;
- `TickHub.add_ticker()`: validates when registering a sub-ticker.

> This function is for internal use in this package only and is not re-exported by `celestialflow.ticker.__init__`. Custom assembly code that really needs to reuse it should import it from `celestialflow.ticker.core_ticker` directly.

## Usage Example

The example below starts no background thread and directly validates `should_tick()` and runtime speed adjustment:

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

Overriding the resource hooks to manage an external connection:

```python
from celestialflow.ticker import TickEvent, Ticker


class SessionTicker(Ticker):
    def __init__(self) -> None:
        self._session = None

    def start(self) -> None:
        if self._session is None:
            self._session = object()  # replace with a real connection

    def stop(self) -> None:
        self._session = None

    def on_tick(self, event: TickEvent) -> None:
        if self._session is not None:
            ...
```

## Notes

1. **Tickers do not produce time**: they only declare a frequency and a callback; the first fire, skipped ticks, and other scheduling behavior are handled by `TickClock`.
2. **`tick_period` is a tick count, not seconds**: actual seconds = `TickClock.interval × tick_period`.
3. **Speed adjustments take effect immediately**: the dispatch path re-reads the attribute on every tick, so no clock restart is needed.
4. **Exceptions are not swallowed silently**: by default they are only printed; if reporting or statistics are needed, override `handle_exception()`, and be careful not to let that callback raise again.
5. **Base-class callbacks are all empty implementations**: after inheriting `Ticker` you usually only need to override `on_tick()`; override `start()` / `stop()` only when resources are involved.
