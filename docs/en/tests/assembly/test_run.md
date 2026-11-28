# tests/assembly/test_run.py

> 📅 Last Updated: 2026/11/26

## Purpose

Validates the resource assembly, start order, and reverse-order cleanup semantics of the two runtime resource context managers in `celestialflow.assembly.core_run` — `run_reporting_resources` and `run_local_resources`:

- On entering the context, start observers, ticker resources, and the clock; on exit, clean up in the order `clock.stop()` → `tickers.stop()` → `observers.stop()`;
- The local entry creates `MetricsObserver` internally and assembles `LifecycleObserver` / `LogObserver`;
- The reporting entry additionally creates `PushObserver` and registers `SnapshotTicker` / `InjectionTicker` into the passed-in `TickHub`;
- `log_level` is normalized through `normalize_log_level`, and an illegal level raises `InvalidOptionError`;
- When the context body raises, the exception propagates outward and resources are still cleaned up.

> The current implementation no longer produces `db_path` (`yield None`); the old multiple assembly entries have been merged into the two context managers listed above.

## Core Test Objects

| Object | Source | Description |
|------|------|------|
| `run_reporting_resources(observers, tickers, injection_target, *, log_level, interval, report)` | `celestialflow.assembly.core_run` | Runtime resource entry with remote reporting |
| `run_local_resources(observers, tickers, *, log_level, interval)` | `celestialflow.assembly.core_run` | Local runtime resource entry (standalone node run / reporting disabled) |
| `MetricsObserver` / `ObserverHub` | `celestialflow.observer` | Metrics write model and observer container |
| `LifecycleObserver` / `LogObserver` | `celestialflow.persist` | Persistence observers |
| `PushObserver` / `SnapshotTicker` / `InjectionTicker` / `InjectionTarget` | `celestialflow.reporter` | Reporting observer, periodic snapshot, and task injection ticker |
| `TickClock` / `TickHub` / `Ticker` / `TickEvent` | `celestialflow.ticker` | Clock, tick hub, and leaf tickers |
| `ReportConfig` / `DEFAULT_REPORT_URL` | `celestialflow.runtime.core_config` | Reporting configuration and default URL |
| `InvalidOptionError` | `celestialflow.runtime.util_errors` | Expected exception for an illegal `log_level` |

## Key Fixtures and Stubs

| Name | Type | Purpose |
|------|------|------|
| `tmp_path` + `monkeypatch.chdir(tmp_path)` | pytest built-in | Switches the working directory to a temporary directory so that lifecycle sqlite files land in the temporary path |
| `ObserverHub._snapshot()` | Internal interface of the library under test | Reads the tuple of currently registered observers, used to assert count, type, and registration content |
| `_InjectionTarget` | In-test stub | Minimal implementation satisfying the `InjectionTarget` protocol; both `inject_tasks` / `inject_terminations` are no-ops |
| `_LoggingTicker` | In-test `Ticker` subclass | Appends `<name>-start` / `<name>-stop` to a shared list in `start()` / `stop()` |
| `_RecordingLifecycleObserver` / `_RecordingLogObserver` | In-test subclasses | Override `stop()` to append `'lifecycle'` / `'log'` to `stopped` after calling `super().stop()` |
| `_RecordingPushObserver` | In-test subclass | Overrides `__init__` / `stop()` to record `'push'` / `'push-stop'` and the actual `base_url` |
| `_RecordingClock` | In-test `TickClock` subclass | Records `'clock-start'` / `'clock-stop'` |
| `monkeypatch.setattr(core_run, ...)` | pytest built-in | Replaces `LifecycleObserver` / `LogObserver` / `PushObserver` / `TickClock` in the `core_run` module namespace |

## Test Coverage Matrix

### `TestTickResources` — local tick resources (2 cases)

| Case | Coverage Goal |
|------|---------|
| `test_starts_tickers_before_clock_and_stops_in_reverse` | Start the tickers inside the hub first, then start the clock; on exit stop the clock first, then the tickers |
| `test_add_ticker_while_running_starts_it` | Adding a ticker to an already-started `TickHub` at runtime calls its `start()` immediately, and it is cleaned up on exit |

### `TestReportingResources` — reporting entry (9 cases)

| Case | Coverage Goal |
|------|---------|
| `test_registers_observers` | Registers 4 observers on entry: metrics + lifecycle + log + `PushObserver` |
| `test_registers_report_tickers` | Registers `SnapshotTicker` and `InjectionTicker` into the passed-in `TickHub`, retrievable via `find()` |
| `test_tick_resources_stop_before_observers` | Event order is `push` → `ticker-start` → `clock-start` → `clock-stop` → `ticker-stop` → `push-stop` |
| `test_stops_persistence_on_exit` | Both lifecycle / log are `stop()`ped on exit |
| `test_cleans_up_when_body_raises` | When the context body raises `RuntimeError`, the exception propagates outward and the persistence observers are still cleaned up |
| `test_uses_report_url_for_push_observer` | `PushObserver` uses `ReportConfig.url` and is stopped on exit |
| `test_uses_default_url_when_report_has_no_url` | `ReportConfig()` constructs `PushObserver` with `DEFAULT_REPORT_URL` |
| `test_log_level_argument` | `log_level='error'` is normalized to `'ERROR'` and written into `LogObserver.log_level` |
| `test_rejects_invalid_log_level` | An illegal level (`'VERBOSE'`) raises `InvalidOptionError` when entering the context |

### `TestLocalResources` — local entry (4 cases)

| Case | Coverage Goal |
|------|---------|
| `test_registers_metrics_and_persistence` | Creates `MetricsObserver` internally, 3 observers in total together with lifecycle / log |
| `test_log_level_argument` | `LogObserver.log_level` comes from the `log_level` argument and is normalized to uppercase |
| `test_rejects_invalid_log_level` | An illegal level raises `InvalidOptionError` |
| `test_stops_persistence_on_exit` | Both lifecycle / log are stopped on exit |

## Key Behavior Details

### Resource Registration and Start/Stop Order

The registration order of the reporting entry is fixed:

1. `MetricsObserver` (created inside the entry)
2. `LifecycleObserver`
3. `LogObserver`
4. `PushObserver`

Afterwards `SnapshotTicker` and `InjectionTicker` are registered into `tickers`, and finally `TickClock(interval, tickers)` is created.

```mermaid
sequenceDiagram
    participant Ctx as context manager
    participant Obs as ObserverHub
    participant Tick as TickHub
    participant Clock as TickClock

    Note over Ctx: register metrics/lifecycle/log/push
    Note over Ctx: register SnapshotTicker / InjectionTicker
    Ctx->>Obs: start()
    Ctx->>Tick: start()
    Ctx->>Clock: start()
    Note over Ctx: yield None
    Note over Ctx: body executes / raises
    Ctx->>Clock: stop()
    Ctx->>Tick: stop()
    Ctx->>Obs: stop()
```

- The start order is "observers → tickers → clock", ensuring that the reporting channel and all tickers are ready when the first tick arrives.
- The exit order is "clock → tickers → observers", avoiding snapshots being enqueued after the push channel has been closed.
- `test_tick_resources_stop_before_observers` asserts the complete event sequence by replacing `PushObserver` and `TickClock`.

### `log_level` Normalization

Both entries call `normalize_log_level(log_level)` first: it strips whitespace, converts to uppercase, and raises `InvalidOptionError` for illegal values. Therefore `log_level='error'` finally results in `LogObserver.log_level == 'ERROR'`.

### Reporting Configuration Branches

| `report` Value | Push Resources Created |
|---------------|----------------|
| `ReportConfig()` | `PushObserver(..., DEFAULT_REPORT_URL, metrics)` + `SnapshotTicker` + `InjectionTicker` |
| `ReportConfig(url=...)` | Same as above, with `base_url` using the explicit address |

The tests observe construction calls and the actual URL by replacing `core_run.PushObserver` with a recording subclass, and send no real HTTP request; the session created inside `PushObserver` is closed when it is `stop()`ped. `SnapshotTicker` handles periodic snapshots, `InjectionTicker` polls injected tasks and termination signals, and the final-state snapshot is supplemented by `PushObserver` on `GraphEndEvent`.

### Context Return Value

Both entries `yield None` and no longer return the lifecycle database path. If a path is needed, look up `LifecycleObserver` in the observer hub and read its `db_path`.

## How to Run

```bash
# Run all
uv run pytest tests/assembly/test_run.py -v

# Reporting entry only
uv run pytest tests/assembly/test_run.py -k "TestReportingResources" -v

# Local entry only
uv run pytest tests/assembly/test_run.py -k "TestLocalResources" -v

# Tick resources only
uv run pytest tests/assembly/test_run.py -k "TestTickResources" -v
```

## Notes

- The tests do not start a real task graph; they only validate resource assembly and lifecycle. The injection target uses the `_InjectionTarget` no-op implementation.
- All replacements are applied to the `core_run` module namespace (e.g. `monkeypatch.setattr(core_run, 'TickClock', ...)`), so references inside the entry under test are intercepted; replacing `celestialflow.ticker.TickClock` directly has no effect.
- The `log_level` / `interval` of both entries are required keyword arguments; the cases pass `DEFAULT_LOG_LEVEL` / `DEFAULT_TICK_INTERVAL` explicitly.
- The event order assertion relies on the implementation detail that "observers start before tickers, and tickers before the clock, with reverse order on exit"; if the assembly order changes, the cases must be updated accordingly.
- See `src/celestialflow/assembly/core_run.py` for the implementation, and `docs/zh-CN/src/assembly/core_run.md` for resource semantics.
