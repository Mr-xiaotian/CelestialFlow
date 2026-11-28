# tests/ticker/test_clock.py

> 📅 Last Updated: 2026/11/26

## Purpose

Verifies the end-to-end time-driven behavior of `celestialflow.ticker.TickClock`: periodic firing and stopping, driving a single ticker directly, the root ticker's `tick_period` filtering, runtime speed adjustment, skipped beats on overrun without catch-up, ticker exception isolation, survival when the root handler's backstop fails, and validation of non-positive intervals.

> This file is the test in the ticker area that uses a real background thread and real time; all periods are on the order of `0.01~0.02` seconds, the only slow-beat sleep is `0.1` seconds, and explicit timeouts are set via `wait_until` / `assert_stays_true`, so the whole file should complete within a few seconds.

## Core Test Objects

| Object | Source | Description |
|------|------|------|
| `TickClock(interval, root, *, name="ticker")` | `celestialflow.ticker` | Background beat clock that anchors scheduled times on `time.monotonic()`; the only time source of the beat tree |
| `TickClock.start()` / `stop()` / `is_running()` | Same as above | Lifecycle control; the first beat fires after one period; `stop` `join`s for at most 5 seconds |
| `TickClock.get_interval()` / `set_interval(v)` | Same as above | Speed adjustment; `set_interval` wakes the wait and re-anchors the scheduled time |
| `Ticker` / `TickHub` / `TickEvent` | `celestialflow.ticker` | Root ticker, distribution center, and beat event |
| `ConfigurationError` | `celestialflow.runtime.util_errors` | Expected exception for non-positive intervals |
| `DEFAULT_TICK_INTERVAL` | `celestialflow.ticker` | Default base-period constant, currently `1.0` seconds (not used directly in this file) |

## Key Helper Objects and Functions

| Name | Purpose |
|------|------|
| `wait_until(cond, *, timeout=5.0, ...)` | From `tests/conftest.py`; polls until the background thread produces the expected event, and calls `pytest.fail` on timeout |
| `assert_stays_true(cond, *, duration=0.3, ...)` | Continuously verifies a condition over a period, used to confirm "no more firing after stop" |
| `RecordingTicker` | Records every received `TickEvent` into `events`; `tick_period` uses the base-class default of 1 |
| `StallOnceTicker` (local class inside a case) | Sleeps `0.1` seconds on the first beat to create lateness, then records each beat's `fired_at` |
| `FailingTicker` (local class inside a case) | Counts and raises `RuntimeError` on every beat, with `handle_exception` collecting the exceptions |
| `BadRoot` (local class inside a case) | Both `on_tick` and `handle_exception` raise, used to verify the clock's last layer of protection |

## Test Coverage Matrix

| Case | Coverage Target |
|------|---------|
| `test_clock_fires_periodically_and_stops` | Periodic firing, `seq` incrementing continuously from 1, and no new beats after stopping |
| `test_clock_drives_single_ticker` | Bypasses the hub and uses a single ticker as the root, with the first beat `seq == 1` |
| `test_clock_honors_root_tick_period` | The root ticker's own `tick_period=2` participates in filtering, so only odd beats are received |
| `test_clock_set_interval_takes_effect` | No events under a 30-second period, but firing starts immediately after `set_interval(0.02)` |
| `test_clock_does_not_catch_up_after_slow_tick` | Missed beats are skipped when a single beat takes longer than the period, and no backlog is re-fired after recovery |
| `test_clock_continues_after_ticker_exception` | The clock keeps running when the hub has already isolated a ticker exception |
| `test_clock_survives_failing_root_handler` | The clock prints a traceback and keeps running when the root ticker fails even in its backstop |
| `test_clock_rejects_non_positive_interval` | Non-positive values in the constructor and in `set_interval` both raise `ConfigurationError` |

## Key Behavior Details

### Periodic Firing and Stopping

```python
ticker = RecordingTicker()
hub = TickHub()
hub.add_ticker(ticker)
clock = TickClock(0.02, hub)

clock.start()
wait_until(lambda: len(ticker.events) >= 3, timeout=2.0)
clock.stop()

assert not clock.is_running()
assert [event.seq for event in ticker.events] == list(range(1, len(ticker.events) + 1))
```

- `start()` creates and starts a daemon thread only when the background thread is not alive; the first beat waits for a full period.
- `stop()` sets the stop flag, calls `notify_all`, and `join`s (at most 5 seconds), clearing the thread reference on success; if the thread cannot exit, it raises `RuntimeStateError` (not covered by this file).
- After stopping, the test observes for another `0.1` seconds and the event count stays unchanged, proving the loop has exited rather than briefly paused.

### Root Ticker and Hub

The root of a `TickClock` can be a `TickHub` or any `Ticker`. On each beat it first calls the root's `should_tick(event)` and calls the root's `on_tick(event)` only on a hit:

- `test_clock_drives_single_ticker` uses `RecordingTicker` directly as the root, verifying that beats are received without going through a hub.
- `test_clock_honors_root_tick_period` sets the root ticker's period to 2 and asserts that all `event.seq % 2 == 1`.

### Runtime Speed Adjustment

```python
clock = TickClock(30.0, ticker)
clock.start()
assert ticker.events == []      # 30-second period, so nothing should fire in a short time
clock.set_interval(0.02)
wait_until(lambda: len(ticker.events) >= 1, timeout=2.0)
```

`set_interval` updates `_interval` under the protection of the condition variable and calls `notify_all`; after being woken, the loop reads the new period and fires immediately if the time is already due, otherwise it waits again. The test finally asserts `clock.get_interval() == 0.02`.

### Skipped Beats on Overrun

`TickClock`'s period is `0.01` seconds, and `StallOnceTicker` sleeps `0.1` seconds on the first beat. The loop computes:

```text
lateness = fired - scheduled
skipped  = int(lateness // interval)   # when lateness > 0
prev_fire = scheduled + skipped * interval
```

After recovery the clock advances the scheduled time beyond the current moment and does not re-fire the backlog. The test proves that there is no "burst catch-up at the moment of recovery" by requiring the minimum interval between adjacent `fired_at` values to be `> 0.001`.

### Exception Isolation and Backstop

| Scenario | Behavior |
|------|------|
| A ticker inside a hub throws | The hub catches it and calls that ticker's `handle_exception`; distribution to the remaining tickers is unaffected |
| The root ticker's `handle_exception` throws again | The clock catches it, prints the traceback, and continues the loop, so the thread does not die silently and stall forever |
| The root is a hub and a child ticker's backstop throws again | The hub's `handle_exception` provides the backstop (see `test_hub.md`) |

`test_clock_continues_after_ticker_exception` waits for `ticker.count >= 3 and len(ticker.errors) >= 3`, and asserts that `clock.is_running()` is still true.

`test_clock_survives_failing_root_handler` uses `capsys` to wait for `"also boom"` to appear on standard error, while asserting that the clock is still running.

```mermaid
sequenceDiagram
    participant C as TickClock
    participant R as Root Ticker
    participant H as TickHub
    participant T as Child Ticker

    C->>R: should_tick(event)
    C->>R: on_tick(event)
    R->>H: on_tick(event)
    H->>T: on_tick(event)
    T-->>H: raise RuntimeError
    H->>T: handle_exception(err)
    H-->>R: returns
    Note over C: the loop continues
```

### Argument Validation

- `TickClock(0.0, ticker)` raises `ConfigurationError` at construction time; `interval <= 0` is always rejected.
- `clock.set_interval(-1.0)` likewise raises `ConfigurationError` and does not change the current period.

## How to Run

```bash
# Run all
uv run pytest tests/ticker/test_clock.py -v

# Lifecycle only
uv run pytest tests/ticker/test_clock.py -k "fires or single or drives" -v

# Speed adjustment and skipped beats only
uv run pytest tests/ticker/test_clock.py -k "interval or catch_up" -v

# Exception isolation only
uv run pytest tests/ticker/test_clock.py -k "exception or failing_root" -v
```

## Notes

- Every background thread is `stop()`ped in `try/finally` to avoid leaking threads after a failing case.
- Assertions do not depend on exact firing counts; they only use stable properties such as `>=` or "all odd"; timeouts are uniformly controlled by `wait_until` to avoid fixed `sleep`s.
- `assert_stays_true(duration=0.1)` is used to confirm no more firing after stopping; if machine scheduling causes false positives, the implementation should be adjusted rather than loosening the assertion.
- `TickClock.stop()` is a no-op for a clock that has not been started (`_thread is None`); for a thread that cannot exit within 5 seconds it raises `RuntimeStateError`.
- The related implementation is in `src/celestialflow/ticker/core_clock.py`; for the semantics, see `docs/zh-CN/src/ticker/core_clock.md`.
