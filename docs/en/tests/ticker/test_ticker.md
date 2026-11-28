# tests/ticker/test_ticker.py

> 📅 Last Updated: 2026/11/26

## Purpose

Verifies the beat-filtering semantics of the `celestialflow.ticker.Ticker` base class: the default `tick_period`, the `should_tick()` behavior after a runtime `set_tick_period`, phase re-anchoring, and the argument validation of non-positive periods. `Ticker` itself is a timer leaf that produces no beats and holds no thread, so all these cases run synchronously.

## Core Test Objects

| Object | Source | Description |
|------|------|------|
| `Ticker` | `celestialflow.ticker` | Timed base class that declares `tick_period: int = 1` and default empty implementations of `on_tick` / `start` / `stop` / `handle_exception` |
| `Ticker.should_tick(event)` | Same as above | The hit condition is `(event.seq - 1) % tick_period == 0` |
| `Ticker.set_tick_period(period)` | Same as above | Changes the period at runtime; an invalid value raises `ConfigurationError` and leaves the original value unchanged on failure |
| `TickEvent` | `celestialflow.ticker` | `seq` participates in filtering; the tests fill the other time fields with `float(seq)` |
| `ConfigurationError` | `celestialflow.runtime.util_errors` | Expected exception for non-positive periods |

## Key Helper Objects and Functions

| Name | Purpose |
|------|------|
| `make_event(seq)` | Builds a `TickEvent` with the given `seq` and `fired_at = wall_time = float(seq)` |
| `BareTicker` | A minimal subclass implementing only `on_tick`, without overriding `tick_period`, used to observe the default value and runtime adjustment |
| `hit_seqs(ticker, upto)` | Calls `ticker.should_tick(make_event(seq))` beat by beat for `1..upto`, returning the list of hit sequence numbers |

> The tests do not start a `TickClock` and do not depend on `TickHub`; they only call the base-class methods directly, so they are fully synchronous with no timing jitter.

## Test Coverage Matrix

| Case | Coverage Target |
|------|---------|
| `test_ticker_default_tick_period_is_one` | The default `tick_period == 1`, and beats 1–5 all hit |
| `test_set_tick_period_takes_effect_on_should_tick` | `set_tick_period(2)` → hits `1,3,5,7`; then setting 3 → hits `1,4,7` |
| `test_set_tick_period_rejects_non_positive` | `set_tick_period(0)` raises `ConfigurationError`, and the original value `3` remains unchanged |

## Key Behavior Details

### Filtering Formula and Phase

`should_tick` takes the modulus with `seq - 1` as the base, so **the 1st beat hits for any valid period**. After changing the period it does not restart counting from the "current beat" but re-anchors to `seq == 1`:

| Period | Hit Sequence Numbers (from 1) |
|:----:|------------------|
| 1 | 1, 2, 3, 4, 5, 6, 7 |
| 2 | 1, 3, 5, 7 |
| 3 | 1, 4, 7 |

The test first calls `set_tick_period(2)` to verify `[1, 3, 5, 7]`, then `set_tick_period(3)` to verify `[1, 4, 7]` — the second adjustment happens on the same object without `seq` advancing, and the result is still anchored to `seq == 1`, showing that the phase is determined solely by `seq` and is independent of when the call happens.

### Argument Validation

`set_tick_period(0)` is checked by `ensure_tick_period` before assignment, which sees `< 1` and raises `ConfigurationError("tick_period must be a positive integer, got 0")`. The test first sets 3, then triggers the exception, and finally asserts `ticker.tick_period == 3`, proving that a failed call does not pollute the original state.

```mermaid
flowchart LR
    A[set_tick_period p] --> B{p < 1?}
    B -- yes --> C[raise ConfigurationError]
    B -- no --> D[self.tick_period = p]
    D --> E[should_tick filters by the new period]
    C --> F[the original value stays unchanged]
```

## How to Run

```bash
# Run all
uv run pytest tests/ticker/test_ticker.py -v

# Default value only
uv run pytest tests/ticker/test_ticker.py -k "default" -v

# Runtime adjustment only
uv run pytest tests/ticker/test_ticker.py -k "set_tick_period" -v
```

## Notes

- These cases run in milliseconds and do not need to wait for any background thread.
- `BareTicker.on_tick` is an empty implementation, and `should_tick` is provided by the base class; if the base class changes the filtering formula (for example to `seq % period`), the hit-sequence assertions in this file would fail immediately.
- The default `start` / `stop` implementations of `Ticker` hold no resources; the start/stop behavior of tickers with real resources (such as `TickClock`, `SnapshotTicker`, and `InjectionTicker`) is covered in `test_clock.md`, `test_snapshot.md`, and `test_inject.md` respectively.
- The related implementation is in `src/celestialflow/ticker/core_ticker.py`; for the semantics, see `docs/zh-CN/src/ticker/core_ticker.md`.
