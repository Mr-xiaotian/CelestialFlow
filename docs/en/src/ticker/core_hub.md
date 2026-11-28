# src/celestialflow/ticker/core_hub.py

> 📅 Last Updated: 2026/11/26

`core_hub.py` defines `TickHub`: the tick **dispatch center**. It inherits `Ticker`, so it can be registered into an upper hub (to join a wider range of ticks) or can take lower hubs in. On every tick it filters by each sub-ticker's own `tick_period` and then forwards.

`TickHub` holds no clock and produces no ticks: time is provided by `TickClock` in [`core_clock.py`](./core_clock.md), which drives the root of the whole tick tree at the assembly layer. Hubs can therefore be nested freely between the root and the branches, and only the clock is the single source of time.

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

| Member | Description |
|------|------|
| `_tickers` | Tuple of current sub-tickers, copy-on-write |
| `_write_lock` | Mutex for the write path |
| `_started` | Whether this hub has been started |
| `add_ticker(ticker)` | Validates `tick_period` and cyclic references, then appends; adding at runtime starts its resources immediately |
| `remove_ticker(ticker)` | Unregisters a ticker; unregistering at runtime releases its resources immediately |
| `__contains__(ticker)` | Checks whether the ticker is registered **directly** on this hub, without recursing into lower hubs |
| `find(ticker_type)` | Finds a ticker of the given type, searching this layer first and then nested hubs recursively |
| `on_tick(event)` | Forwards hit ticks to sub-tickers in registration order |

### Registration and Unregistration

`add_ticker()` performs the following in order:

1. `ensure_tick_period(ticker.tick_period)`: `tick_period` must be `>= 1`;
2. `_reject_cycle(ticker)`: rejects registrations that would create a hub cycle;
3. Under the protection of `_write_lock`, checks whether it is already registered and reads `_started`;
4. If this hub has already started, calls `ticker.start()` before publishing, so a ticker added at runtime is ready when it receives the first tick;
5. Under the protection of `_write_lock`, replaces the whole tuple with `(*self._tickers, ticker)`.

`remove_ticker()` confirms existence and removes it under the lock, and if this hub has already started, calls `ticker.stop()` afterwards.

> Registering the same instance twice raises `ConfigurationError("ticker is already registered")`; unregistering a ticker that is not registered raises `ConfigurationError("ticker is not registered")`. Validation uses `is`, i.e. the same object.

### Cycle Detection

`_reject_cycle()` searches downward only along **nested `TickHub`s**:

- `ticker is self` → `ConfigurationError("cannot register a TickHub into itself")`;
- If `ticker` is not a `TickHub`, it passes immediately (an ordinary ticker holds no other hub, so no cycle can form);
- Otherwise a stack-based DFS visits all nested hubs inside that hub; if `self` is encountered, it raises
  `ConfigurationError("cyclic TickHub registration detected: ...")`.

This prevents hub cycles such as A → B → A from recursing infinitely during dispatch.

### Copy-on-Write

```mermaid
flowchart LR
    subgraph Writer["write path add_ticker / remove_ticker"]
        W1["ensure_tick_period"] --> W2["_reject_cycle"] --> W3["acquire _write_lock"]
        W3 --> W4["_tickers = new tuple<br/>replace the reference wholesale"]
    end

    subgraph Reader["read path on_tick / find / __contains__"]
        R1["_snapshot()<br/>returns the current tuple directly"] --> R2["iterate the immutable tuple"]
    end

    W4 -.->|new tuple| R1
```

- The tuple is immutable and writers replace the reference wholesale;
- The read path `_snapshot()` neither locks nor copies;
- Therefore, adding or removing tickers during dispatch does not break the current iteration, and iterators always see some complete version.

### Lookup

`find(ticker_type)` first searches tickers registered **directly on this layer** in registration order and returns on the first hit; on a miss it recurses into nested hubs in registration order. Registrations closer to the caller therefore take priority. Matching uses `isinstance`, so subclass instances also match.

```python
hub = TickHub()
hub.add_ticker(metrics_ticker)      # a custom Ticker subclass
found = hub.find(MetricsTicker)     # returns metrics_ticker; returns None if not found
```

### Lifecycle

| Method | Behavior |
|------|------|
| `start()` | Idempotent; if some ticker's `start()` raises, rolls back the already-started tickers in reverse order (`stop()` exceptions are suppressed), resets `_started=False`, and re-raises the original exception; tickers not yet started are not touched |
| `stop()` | Idempotent; stops all tickers in **reverse** registration order; an exception thrown by a single `stop()` does not interrupt the cleanup of the remaining tickers, and after all are processed the exceptions are aggregated into `ExceptionGroup("failed to stop tickers", ...)` and raised |

> `start()` sets `_started` to `True` before starting tickers one by one, so a ticker added through `add_ticker()` during startup is also started immediately. If startup fails, `_started` is rolled back to `False`.

### Dispatch and Exception Isolation

```mermaid
flowchart TD
    A["on_tick(event)"] --> B["snapshot = _snapshot()"]
    B --> C{"any ticker left?"}
    C -->|yes| D{"ticker.should_tick(event)?"}
    D -->|no| C
    D -->|yes| E["try: ticker.on_tick(event)"]
    E -->|normal| C
    E -->|raises| F["ticker.handle_exception(exception)"]
    F -->|normal| C
    F -->|raises again| G["self.handle_exception(fallback)"]
    G -->|normal| C
    G -->|raises again| H["exception propagates to the parent hub / clock"]
    C -->|no| I["end"]
```

| Scenario | Result |
|------|------|
| A sub-ticker's `on_tick()` raises | That ticker's own `handle_exception()` is called and the other tickers continue |
| That ticker's `handle_exception()` also raises | Handed to **this hub's** `handle_exception()` as the fallback |
| This hub's `handle_exception()` also raises | The exception escapes `TickHub.on_tick()` and is handled by the parent hub or `TickClock` |
| `TickHub` is nested inside another hub | The parent hub catches it and calls this hub's `handle_exception()` as the fallback |

### Nesting and Whole-Subtree Scaling

`TickHub` inherits `Ticker.tick_period` (default `1`). The parent also performs `should_tick()` before calling a sub-hub's `on_tick()`, so setting `tick_period` on a sub-hub can **lower the trigger frequency of its whole subtree at once**:

```text
TickClock(interval=1.0)
└── root Hub (tick_period=1)
    ├── ticker A (tick_period=1)   → every 1 second
    └── sub Hub (tick_period=5)     → entered once every 5 seconds
        ├── ticker B (tick_period=1) → effectively 5 seconds
        └── ticker C (tick_period=2) → effectively 10 seconds
```

## Usage Example

The example below calls `on_tick()` directly to validate filtering by `tick_period` and the behavior of nested hubs:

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

Nested hubs and `find()`:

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

Cycle references are rejected:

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

## Notes

1. **Registration order is execution order**: tickers hit within the same tick execute serially in `add_ticker()` order.
2. **Exceptions do not interrupt the remaining tickers**: a single ticker's failed `on_tick()` only affects itself; only a fallback failure escapes this layer.
3. **`handle_exception()` should not raise again**: if it raises, the exception escapes the current hub; although the parent / clock provides another fallback, the dispatch of the remaining tickers in the current tick is lost.
4. **Cycle detection only looks at hubs**: an ordinary ticker holding a hub reference internally is not detected; avoid driving the parent hub in reverse from a custom ticker.
5. **Copy-on-write suits read-heavy, write-light workloads**: frequent additions and removals at runtime create new tuples but never block ongoing reads.
6. **`find()` returns only the first match**: this layer takes priority over nested layers; to get all matches, iterate `_snapshot()` yourself or search layer by layer.
