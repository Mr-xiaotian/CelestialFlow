# tests/runtime/test_types.py

> 📅 Last Updated: 2026/11/26

## Purpose
Verifies the value objects, context manager, optional-locking value wrapper, lifecycle status enum, and event constants in `celestialflow.runtime.util_types`, ensuring they are correctly used at runtime by the various nodes/queues.

## Core Test Objects
- `TerminationSignal`: The termination sentinel, carrying `id` and `source`.
- `TerminationIdPool`: The termination signal ID pool.
- `NoOpContext`: An empty context manager, usable to disable locking.
- `ValueWrapper`: A thread-safe counter wrapper that can build its own lock, reuse an external lock, or be passed a `NoOpContext` to disable locking.
- `NodeStatus`: A lifecycle status `IntEnum`.
- `CTreeEvent`: A collection of event name constants, currently containing `task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge`.

## Test Coverage Matrix

| Test Class | Case Count | Coverage Goals |
|--------|--------|---------|
| `TestUtilTypes` | 22 | `TerminationSignal` (3), `TerminationIdPool` (3), `NoOpContext` (3), `ValueWrapper` (8), `NodeStatus` (3), `CTreeEvent` (2) |

### Group Details

| Group | Case Count | Coverage Points |
|------|--------|--------|
| `TerminationSignal` | 3 | Default parameters, custom parameters, partial keyword parameters only |
| `TerminationIdPool` | 3 | Non-empty list, empty list boundary, single-element list |
| `NoOpContext` | 3 | Entering/exiting a `with` statement, exception passthrough, direct calls to `__enter__` / `__exit__` |
| `ValueWrapper` | 8 | Basic read/write, read/write with lock, lock context, `get_lock` returning an external lock / a self-built lock / `NoOpContext`, self-built lock instances being independent, negative values |
| `NodeStatus` | 3 | Enum values, comparison of `IntEnum` with integers, member count |
| `CTreeEvent` | 2 | Task-related constants, termination-related constants |

## Coverage Points
- Construction semantics of `TerminationSignal` / `TerminationIdPool`.
- Context manager behavior and exception passthrough of `NoOpContext`.
- Read/write semantics of `ValueWrapper` in the three modes: with lock, reusing a lock, and locking disabled.
- Enum values of `NodeStatus` and `CTreeEvent`.

## Key Scenarios
- `TerminationSignal` defaults to `id == -1`, `source == "input"`; supports partial keyword construction with `_id`/`source`.
- `ValueWrapper.get_lock()` returns that lock when a `Lock` is passed; returns a real self-built lock when none is passed; returns that instance when a `NoOpContext` is explicitly passed (read/write without locking).
- Each self-built lock of a `ValueWrapper` is independent and not shared across instances.
- `ValueWrapper.add()` / `get()` modify/read the value while holding the lock; tests manually enter the lock context via `with v.get_lock()` to verify the semantics.
- `NodeStatus` is an `IntEnum`, comparable with integers, with 3 members.
- `CTreeEvent` task constants include `TASK_INPUT`, `TASK_SUCCESS`, `TASK_ERROR`, `TASK_RETRY`, `TASK_SKIP`, and termination constants include `TERMINATION_INPUT`, `TERMINATION_MERGE`.

## How to Run

```bash
uv run pytest tests/runtime/test_types.py -v
uv run pytest tests/runtime/test_types.py -k "value_wrapper or noop" -v
uv run pytest tests/runtime/test_types.py -k "termination" -v
```

## Notes
- The test code is located at `tests/runtime/test_types.py`, and the corresponding implementation is at `src/celestialflow/runtime/util_types.py`.
- `CTreeEvent` assertions use complete event names (`TASK_RETRY == "task.retry"`) and do not rely on prefix constants; `TASK_SKIP` is asserted in the same case as well.
- This file does not cover `NodeMetrics` and `MetricsView` in the same module (`NodeMetrics` is constructed and used in `tests/reporter/test_snapshot.py`).
- `test_value_wrapper_defaults_to_real_lock` uses `type(threading.Lock())` for the `isinstance` check, so as to remain compatible with older Python versions where `threading.Lock` is a factory function.
