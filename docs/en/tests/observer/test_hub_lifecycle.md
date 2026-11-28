# tests/observer/test_hub_lifecycle.py

> 📅 Last Updated: 2026/11/26

## Purpose

Validates the resource lifecycle contract of the observer system: the `start()` / `stop()` of the `Observer` base class hold no resources by default and can be called directly; when `ObserverHub` acts as a composite container, it starts observers in registration order and stops them in reverse order, rolls back already-started observers in reverse order when startup fails, and aggregates stop failures into an `ExceptionGroup` without interrupting the cleanup of the remaining observers.

## Core Test Objects

| Class / Function | Source | Description |
|-----------|------|------|
| `Observer` | `celestialflow.observer` | Observer base class whose default `start()` / `stop()` are empty implementations |
| `ObserverHub` | `celestialflow.observer` | Observer distribution center that is also an `Observer` subclass; orchestrates the start/stop of its internal observers |
| `LifecycleObserver` | Defined in this test file | Recording observer: appends `start:<name>` / `stop:<name>` to a shared `log`, and can raise `RuntimeError` according to `fail_on_start` / `fail_on_stop` |

> The `LifecycleObserver` in this file is only a test recorder; despite the shared name it has nothing to do with `celestialflow.persist.LifecycleObserver` (the lifecycle persistence observer).

## Test Coverage Matrix

| Case | Coverage Target |
|------|---------|
| `test_base_observer_start_stop_are_noop` | `Observer().start()` and `Observer().stop()` can be called directly, holding no resources and raising no errors |
| `test_hub_starts_in_order_and_stops_in_reverse` | After registering `a` and `b`, `hub.start()` produces `["start:a", "start:b"]`; `hub.stop()` produces `["stop:b", "stop:a"]` |
| `test_hub_rolls_back_started_observers_on_start_failure` | Register `a` (normal), `b` (whose `start` raises `RuntimeError("b start")`), and `c` (normal); `hub.start()` raises `b start` and the log is `["start:a", "stop:a"]`, i.e. only already-started observers are rolled back in reverse, and `c` is never started |
| `test_hub_stop_aggregates_failures_and_keeps_stopping` | Register `a` (normal) and `b` (whose `stop` raises); `hub.stop()` raises `ExceptionGroup`, while `a` is still stopped (the log is `["stop:a"]`) |

## Key Flow

```mermaid
sequenceDiagram
    participant C as Caller
    participant H as ObserverHub
    participant A as observer a
    participant B as observer b
    C->>H: start()
    H->>A: start()
    A-->>H: Success, recorded in started
    H->>B: start()
    B-->>H: Throws exception
    H->>A: stop() (reverse rollback, exception suppressed)
    H-->>C: Re-throws the original exception
```

```mermaid
stateDiagram-v2
    [*] --> Starting: start()
    Starting --> Started: All start() succeed
    Starting --> RolledBack: Some start() fails
    RolledBack --> [*]: stop already-started ones in reverse, then throw the original exception
    Started --> Stopping: stop()
    Stopping --> [*]: stop in reverse; failures aggregated into ExceptionGroup
```

## Boundary Conditions and Semantics

- **Startup order**: Iterates over a snapshot of the observers strictly in registration order; once any observer's `start()` raises, the subsequent observers are no longer started.
- **Rollback on startup failure**: Only the observers that started successfully are stopped in reverse order; exceptions during rollback are swallowed by `suppress`, and the original startup exception is ultimately re-raised, avoiding masking the root cause.
- **Stop order**: Calls `stop()` in reverse registration order, symmetric to the startup order.
- **Stop failure aggregation**: An exception raised by a single observer's `stop()` is only collected, not interrupting the loop; after all are processed, `ExceptionGroup("failed to stop observers", exceptions)` is raised.
- **No explicit closed state**: `ObserverHub` does not maintain a `closed` flag, and `stop()` can be called repeatedly, each time stopping every observer in reverse again; therefore "repeated start/stop safety" depends on `Observer.stop()` being idempotent (as required by the base class contract), and this file does not directly assert repeated start/stop at the hub level.
- **Behavior after shutdown**: `stop()` neither clears the registered observers nor disables event distribution; `on_event()` and `find()` are unaffected by the start/stop state.

## How to Run

```bash
# Run all
pytest tests/observer/test_hub_lifecycle.py -v

# Run startup orchestration cases only
pytest tests/observer/test_hub_lifecycle.py -k "start" -v

# Run stop orchestration cases only
pytest tests/observer/test_hub_lifecycle.py -k "stop" -v
```

## Notes

- The cases construct `ObserverHub` directly and do not depend on `TaskExecutor` / `TaskGraph`, so they cover only the hub's own orchestration logic and not when `observers.start()` / `observers.stop()` are called by the run entry points (`run_local_resources` / `run_reporting_resources`).
- The shared `log` list is `clear()`ed between the two assertions, to verify the startup sequence and the stop sequence separately.
- The related implementation is located in `src/celestialflow/observer/core_hub.py` (`start` / `stop`) and `src/celestialflow/observer/core_observer.py` (base-class default implementations).
