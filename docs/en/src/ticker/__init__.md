# src/celestialflow/ticker/__init__.py

> 📅 Last Updated: 2026/11/26

`ticker` is CelestialFlow's **time-driven module**, composed of three layers:

1. **Time source**: `TickClock` produces ticks at a fixed base interval in a dedicated background thread;
2. **Dispatch layer**: `TickHub` forwards ticks layer by layer after filtering by each sub-ticker's `tick_period`, and hubs can be nested freely;
3. **Leaf handlers**: `Ticker` declares "how many ticks apart it cares" and implements `on_tick()`.

It is independent of the event-driven `observer` / `funnel` and can be combined on demand where used. A typical use is the reporting chain of `reporter`: `SnapshotTicker` pushes a status snapshot every tick, and `InjectionTicker` pulls remote injections every 5 ticks.

## Exported Symbols

```python
__all__ = [
    "DEFAULT_TICK_INTERVAL",
    "TickClock",
    "TickEvent",
    "TickHub",
    "Ticker",
]
```

| Symbol | Source | Description |
|------|------|------|
| `DEFAULT_TICK_INTERVAL` | `core_clock.py` | Default base interval `1.0` seconds; the graph / node run entries use it as the default `interval` |
| `TickClock` | `core_clock.py` | Time source; a background daemon thread produces `TickEvent` at the base interval and drives the root ticker |
| `TickEvent` | `core_event.py` | Immutable timing snapshot of one tick (`seq`, `fired_at`, `wall_time`) |
| `TickHub` | `core_hub.py` | Tick dispatch center; itself a `Ticker`, nestable and registrable into an upper hub |
| `Ticker` | `core_ticker.py` | Timer leaf that declares `tick_period` and provides `should_tick()` / `on_tick()` / `start()` / `stop()` / `handle_exception()` |

> `ensure_tick_period()` is defined in `core_ticker.py` but is not re-exported by the package-level `__init__.py`; import it from `celestialflow.ticker.core_ticker` when needed.

## Class Relationships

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
    TickClock --> Ticker : drives the root ticker
    TickHub o-- Ticker : holds sub-tickers
    TickClock ..> TickEvent : creates one per tick
    TickHub ..> TickEvent : forwards
```

## Layered Structure

```mermaid
flowchart LR
    subgraph Time["time source"]
        C["TickClock<br/>background daemon thread<br/>base interval interval"]
    end

    subgraph Dispatch["dispatch layer"]
        H["TickHub<br/>filters by tick_period"]
        H2["nested TickHub<br/>can scale further"]
    end

    subgraph Leaves["leaf tickers"]
        S["SnapshotTicker<br/>tick_period=1"]
        I["InjectionTicker<br/>tick_period=5"]
        C2["custom Ticker"]
    end

    C -->|TickEvent| H
    H --> H2
    H --> S
    H --> I
    H2 --> C2
```

`TickClock` knows only one root ticker; `TickHub` is responsible for broadcasting. A leaf ticker can be attached to the root hub or to any nested hub, forming a tree-shaped tick dispatch structure.

## Tick Scaling

All tickers share the base interval of the same `TickClock`, but each declares "run once every how many ticks" through `tick_period`:

```text
actual period = TickClock.interval × ticker.tick_period
```

| `interval` | `tick_period` | Actual Period | Hit `seq` |
|:----------:|:-------------:|:--------:|:------------:|
| 1.0 seconds | 1 | 1 second | 1, 2, 3, 4, … |
| 1.0 seconds | 2 | 2 seconds | 1, 3, 5, 7, … |
| 1.0 seconds | 5 | 5 seconds | 1, 6, 11, 16, … |
| 0.5 seconds | 5 | 2.5 seconds | 1, 6, 11, 16, … |

> The filter formula is `(seq - 1) % tick_period == 0`, so **tick 1 always hits**; after changing it at runtime via `set_tick_period()`, the phase is re-anchored to `seq == 1`.

## Usage Example

The example below starts a clock with a base interval of 0.1 seconds and lets two tickers run every tick and every 2 ticks respectively. The example finishes in about 0.5 seconds:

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

Possible output (the exact tick count depends on scheduling):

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

## File Descriptions

| File | Key Content |
|------|---------|
| [`core_clock.py`](./core_clock.md) | Background clock thread, scheduled-time anchoring, no catch-up on skipped ticks, start/stop semantics |
| [`core_event.py`](./core_event.md) | Meaning of the three `TickEvent` fields, the difference between monotonic and wall-clock time |
| [`core_hub.py`](./core_hub.md) | Registration/unregistration, cycle detection, copy-on-write, nesting, and per-ticker exception isolation |
| [`core_ticker.py`](./core_ticker.md) | Filter formula, runtime speed adjustment, resource lifecycle hooks, exception handling contract |

## Notes

1. **Single time source**: only `TickClock` produces ticks; neither `TickHub` nor `Ticker` holds a thread or keeps time on its own.
2. **Nestable**: a hub can serve as the root of the clock or be registered into another hub; cyclic references are rejected.
3. **Serial execution**: within one tick, all hit tickers execute inline in the clock thread in registration order; a slow ticker delays subsequent ticks, so work should be written into a queue when asynchronous decoupling is needed.
4. **No catch-up**: when processing overruns and several periods are missed, the clock only advances the scheduled anchor and never back-fills bursts of ticks.
5. **Exception isolation has two layers**: an exception thrown by a ticker's `on_tick()` is handed to its own `handle_exception()`; if that raises again, it is handed to the owning hub; only a final failure causes the clock to print a traceback and continue.
6. **Re-exported at the package root**: `TickClock` / `TickEvent` / `TickHub` / `Ticker` are also re-exported by `celestialflow/__init__.py`, so you can use `from celestialflow import TickClock, Ticker` directly; `DEFAULT_TICK_INTERVAL` is exported only from `celestialflow.ticker`.
