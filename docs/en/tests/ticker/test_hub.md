# tests/ticker/test_hub.py

> 📅 Last Updated: 2026/11/26

## Purpose

Verifies the distribution, lookup, registration-validation, and lifecycle semantics of `celestialflow.ticker.TickHub`:

- Fans out the same beat to all registered tickers, and each ticker filters independently by its own `tick_period`;
- A runtime `set_tick_period` immediately affects subsequent distribution;
- A nested hub filters layer by layer before delivering the beat to the tickers below;
- `find` prefers the current level and then recurses into nested hubs, while `in` only checks direct registration;
- Rejects self registration, cyclic references, duplicate registration, and invalid `tick_period`;
- Starts in registration order and stops in reverse order, rolls back on startup failure, and aggregates stop failures into an `ExceptionGroup`;
- Adding / removing tickers at runtime immediately starts / releases their resources.

## Core Test Objects

| Object | Source | Description |
|------|------|------|
| `TickHub` | `celestialflow.ticker` | A `Ticker` subclass that holds a tuple of child tickers updated via copy-on-write |
| `TickHub.add_ticker(ticker)` | Same as above | Validates the period, cyclic references, and duplicate registration before appending; calls `ticker.start()` first if the hub has already started |
| `TickHub.remove_ticker(ticker)` | Same as above | Unregisters; calls `ticker.stop()` immediately if the hub has started; raises `ConfigurationError` when not registered |
| `TickHub.on_tick(event)` | Same as above | Iterates over the snapshot, calls `on_tick` after filtering, hands exceptions to that ticker's `handle_exception`, and the hub provides the backstop if that raises again |
| `TickHub.find(type)` | Same as above | Checks the current level first, then recurses into nested hubs in registration order, matching with `isinstance` |
| `TickHub.__contains__` | Same as above | Only checks direct registration, without recursion |
| `TickHub.start()` / `stop()` | Same as above | Idempotent lifecycle; startup failure rolls back in reverse order, and stop failures are aggregated into an `ExceptionGroup` |
| `Ticker` | `celestialflow.ticker` | Timed base class; `tick_period` defaults to 1 |
| `ConfigurationError` | `celestialflow.runtime.util_errors` | Expected exception for illegal registration / unregistration |

## Key Fakes and Helper Functions

| Name | Purpose |
|------|------|
| `make_event(seq)` | Builds a `TickEvent` with the given `seq` and `fired_at` / `wall_time` both equal to `float(seq)` |
| `RecordingTicker(tick_period=1)` | Assigns `self.tick_period` directly in `__init__` (without going through `set_tick_period`) and appends the hit `event.seq` to `seqs` |
| `LifecycleTicker(log, name, *, fail_on_start=False, fail_on_stop=False)` | Records `start:name` / `stop:name`, and can raise `RuntimeError` on start or stop as needed, used to verify lifecycle order and rollback |
| `FailingTicker` (local class inside a case) | `on_tick` raises `RuntimeError("boom")`, and it overrides `handle_exception` to collect exceptions |
| `BadTicker` / `RecordingHub` (local classes inside a case) | Both the ticker's callback and the backstop raise; the hub overrides `handle_exception` to collect backstop exceptions |
| `SpecialTicker` (local class inside a case) | A `RecordingTicker` subclass, used to verify the `isinstance` matching of `find` |

## Test Coverage Matrix

| Group | Case | Coverage Target |
|------|------|---------|
| Distribution | `test_hub_fans_out_to_all_tickers` | Both tickers receive `seq == 1` on a single beat |
| Distribution | `test_hub_filters_by_tick_period` | Periods 1 and 2 hit `[1,2,3,4,5]` / `[1,3,5]` respectively |
| Distribution | `test_hub_picks_up_runtime_tick_period_change` | After changing to period 3 at runtime, the cumulative hits are `[1,2,3,4,7]` |
| Distribution | `test_hub_forwards_to_nested_hub` | Outer hub → inner hub with period 2 → ticker with period 3, with hits `[1,7]` |
| Distribution | `test_hub_isolates_ticker_exceptions` | The failing ticker's exception is collected by itself, and subsequent tickers still receive that beat |
| Distribution | `test_hub_backstops_ticker_exception` | When the ticker's `handle_exception` raises again, the hub provides the backstop and subsequent tickers are unaffected |
| Lookup | `test_hub_find_returns_direct_ticker` | Returns the matching ticker registered directly at this level |
| Lookup | `test_hub_find_recurses_into_nested_hub` | Recurses into a nested hub when there is no hit at this level |
| Lookup | `test_hub_find_prefers_direct_registration` | Direct registration at this level takes precedence over a match in a nested hub |
| Lookup | `test_hub_find_matches_subclass` | `find(Ticker)` hits the `RecordingTicker` subclass |
| Lookup | `test_hub_find_returns_none_when_missing` | Returns `None` when there is no match |
| Lookup | `test_hub_contains_reports_direct_registration` | `in` only checks direct registration and does not recurse into nested hubs |
| Registration | `test_hub_rejects_self_registration` | `hub.add_ticker(hub)` raises `ConfigurationError` |
| Registration | `test_hub_rejects_cycle_registration` | After `a → b`, `b.add_ticker(a)` raises `ConfigurationError` |
| Registration | `test_hub_rejects_duplicate_registration` | Registering the same ticker twice raises `ConfigurationError` |
| Registration | `test_hub_rejects_invalid_tick_period` | Registering a ticker with `tick_period=0` raises `ConfigurationError` |
| Registration | `test_hub_remove_ticker` | After unregistration it no longer receives distribution and can be re-registered |
| Registration | `test_hub_remove_unknown_ticker_raises` | Unregistering an unregistered ticker raises `ConfigurationError` |
| Lifecycle | `test_hub_starts_in_order_and_stops_in_reverse` | Startup order `a,b`, stop order `b,a` |
| Lifecycle | `test_hub_start_and_stop_are_idempotent` | Repeated start / stop does not touch resources again |
| Lifecycle | `test_hub_rolls_back_started_tickers_on_start_failure` | When `b` fails to start, the already-started `a` is rolled back in reverse and `c` is not started |
| Lifecycle | `test_hub_start_retry_after_failure_starts_all_tickers` | Starting again after a failure retries all tickers |
| Lifecycle | `test_hub_stop_aggregates_failures_and_keeps_stopping` | A single ticker's stop failure does not interrupt the cleanup of the rest, and an `ExceptionGroup` is finally raised |
| Lifecycle | `test_hub_add_ticker_while_started_starts_resources` | A ticker added at runtime has its resources started immediately |
| Lifecycle | `test_hub_remove_ticker_while_started_stops_resources` | A ticker removed at runtime has its resources released immediately |

## Key Behavior Details

### Distribution and Filtering

`TickHub.on_tick` iterates over `_snapshot()` (a reference to the current ticker tuple) and, for each ticker, first calls `should_tick(event)` and calls `on_tick(event)` only on a hit. The period semantics are entirely provided by `Ticker`:

```text
should_tick(event) == (event.seq - 1) % tick_period == 0
```

Therefore the 1st beat hits for any valid period. `test_hub_filters_by_tick_period` delivers `seq = 1..5`:

| ticker | `tick_period` | Hit Sequence |
|--------|:-------------:|----------|
| `every` | 1 | 1, 2, 3, 4, 5 |
| `every_other` | 2 | 1, 3, 5 |

### Runtime Adjustment

First delivers `1..3` with period 1, and the ticker records `[1,2,3]`; then `ticker.set_tick_period(3)` is called and `4..9` are delivered. The filtering formula makes `4` and `7` hit, so `seqs == [1, 2, 3, 4, 7]` in the end.

### Nested Hub

`test_hub_forwards_to_nested_hub` builds three layers:

```text
outer(period=1) → inner(period=2) → ticker(period=3)
```

The outer layer forwards every beat; the inner layer hits `1,3,5,7,9` according to `(seq-1) % 2 == 0`; the ticker then filters again according to `(seq-1) % 3 == 0`, and only `1` and `7` satisfy both (the compound period is equivalent to `lcm(2,3)=6`).

```mermaid
flowchart LR
    E[TickEvent] --> H[TickHub.on_tick]
    H --> S["_snapshot() tuple"]
    S --> F1{ticker.should_tick?}
    F1 -- no --> N[skip]
    F1 -- yes --> O[ticker.on_tick]
    O -- raises --> X[ticker.handle_exception]
    X -- raises again --> Y[hub.handle_exception backstop]
```

### Lookup Semantics

- **`find`**: Scans the current level first and returns on a hit; on a miss it recurses into nested hubs in registration order, so registrations closer to the caller take precedence; matching uses `isinstance`, so subclass instances hit as well; returns `None` when nothing matches in the whole tree.
- **`in`**: Only compares object identity within the current-level tuple and does not recurse into nested hubs. In the test the ticker is registered in the inner hub, so `ticker in inner` is true, `ticker not in outer` is true, and `inner in outer` is true.

### Registration Validation

- **Invalid period**: `add_ticker` first calls `ensure_tick_period(ticker.tick_period)`, and `tick_period < 1` raises `ConfigurationError` directly.
- **Self registration**: when `ticker is self`, it raises `ConfigurationError("cannot register a TickHub into itself")`.
- **Cyclic reference**: the deep traversal is performed only when the object to register is a `TickHub`. The test first establishes `a → b`, then attempts `b → a`; starting from the pending `a`, it traverses its descendants (including `b`) and finds that `self` (i.e. `b`) is already in the chain, meaning a cycle would form. The traversal uses a `seen` set to avoid repeated visits.
- **Duplicate registration**: checked by object identity; if already registered, it raises `ConfigurationError("ticker is already registered")`.

### Lifecycle

| Scenario | Behavior |
|------|------|
| `start()` | Idempotent; calls each `ticker.start()` in registration order; if any fails, `stop()`s the already-started ones in reverse (exceptions are `suppress`ed), resets the started flag, and re-raises the original exception |
| `stop()` | Idempotent; calls each `ticker.stop()` in reverse registration order; a single failure does not interrupt the cleanup of the rest, and after all are done the exceptions are aggregated into `ExceptionGroup("failed to stop tickers", ...)` and raised |
| `add_ticker` after start | Starts the new ticker's resources first, then publishes it to the tuple |
| `remove_ticker` after start | Removes it from the tuple first, then stops its resources |

`test_hub_start_retry_after_failure_starts_all_tickers` sets `failing._fail_on_start` back to `False` after the first startup failure; calling `start()` again traverses all tickers again, with the log `["start:a", "stop:a", "start:a", "start:b"]`.

## How to Run

```bash
# Run all
uv run pytest tests/ticker/test_hub.py -v

# Distribution and filtering only
uv run pytest tests/ticker/test_hub.py -k "fans_out or filters or runtime or nested" -v

# Lookup only
uv run pytest tests/ticker/test_hub.py -k "find or contains" -v

# Registration validation only
uv run pytest tests/ticker/test_hub.py -k "rejects or remove" -v

# Lifecycle only
uv run pytest tests/ticker/test_hub.py -k "start or stop or while_started" -v
```

## Notes

- All cases call `hub.on_tick(...)` directly without starting background threads, and run in milliseconds.
- `RecordingTicker` writes `self.tick_period` directly in `__init__`, bypassing the validation of `set_tick_period`; therefore `tick_period=0` can be constructed, which is used to verify the registration-time validation of `add_ticker`.
- The copy-on-write design is not directly asserted for concurrency safety in this file; it is only covered indirectly through registration / distribution behavior.
- `LifecycleTicker` does not override `tick_period` and uses the base-class default of 1; its `start` / `stop` overrides only record logs or raise exceptions, and hold no real resources.
- The related implementation is in `src/celestialflow/ticker/core_hub.py`; for the semantics, see `docs/zh-CN/src/ticker/core_hub.md`.
