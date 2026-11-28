# tests/reporter/test_inject.py

> 📅 Last Updated: 2026/11/26

## Purpose

Verifies the remote injection pull behavior of `celestialflow.reporter.InjectionTicker`: the handler owns its own HTTP session and GETs `/api/pull_injection` on a `tick_period = 5` beat, handing the returned task mapping and termination sequence to `InjectionTarget` in order; it also covers the boundaries of not being started, pull failure, injection failure, and idempotent session creation / closing.

## Core Test Objects

| Object | Source | Description |
|------|------|------|
| `InjectionTicker` | `celestialflow.reporter` | Tick handler (a `Ticker` subclass) with `tick_period = 5`; constructor arguments `(base_url, session_id, target)` |
| `InjectionTicker.start()` / `stop()` | Same as above | Creates / closes the self-owned `requests.Session`, both idempotent |
| `InjectionTicker.on_tick(event)` | Same as above | Pulls and injects on each trigger; raises `InitializationError` when not `start`ed, and `ReporterError` on non-2xx |
| `InjectionTarget` | `celestialflow.reporter` | Protocol: `inject_tasks(Mapping[str, Iterable[Any]])` + `inject_terminations(Sequence[str])` |
| `TickEvent` | `celestialflow.ticker` | Constructed directly by the tests, without relying on a real clock |
| `InitializationError` / `ReporterError` | `celestialflow.runtime.util_errors` | Expected exceptions for not-initialized / pull failure |

## Key Fakes and Helper Functions

| Name | Purpose |
|------|------|
| `FakeResponse` | Simulates a successful response: `ok = True`, `status_code = 200`, and `json()` returns a preset payload |
| `FakeFailResponse` | Simulates a failed response: `ok = False`, `status_code = 500`, and `json()` returns `{}` (which should not be called) |
| `FakeSession` | A `requests.Session` stand-in that records `(url, params, timeout)` into `gets`, and sets `closed = True` on `close()` |
| `FakeTarget` | An `InjectionTarget` stand-in that appends each injected `tasks` / `terminations` to a list |
| `make_event(seq)` | Builds a `TickEvent` with the given `seq` and `fired_at` / `wall_time` fixed to `0.0` |
| `RaisingTarget` (local class inside a case) | Inherits `FakeTarget`; `inject_tasks` raises `RuntimeError("unknown node")` |
| `RecordingSession` (local class inside a case) | Records the session instances created, used to verify the idempotency of `start` / `stop` |

## Test Coverage Matrix

| Case | Coverage Target |
|------|---------|
| `test_injection_handler_pulls_and_injects` | Pull URL, the `session_id` query parameter, and the injection order of tasks and terminations |
| `test_injection_handler_raises_on_pull_failure` | Non-2xx raises `ReporterError` and no injection is performed |
| `test_injection_handler_propagates_inject_failure` | Task injection exceptions propagate upward without being wrapped, and termination injection is not executed |
| `test_injection_handler_tick_period_is_five` | `tick_period == 5`, with hitting ticks at `1, 6, 11` |
| `test_start_creates_session_idempotently` | Two consecutive `start()` calls create only one session |
| `test_stop_closes_session_idempotently` | Two consecutive `stop()` calls raise no errors and the session is closed |
| `test_on_tick_without_start_raises` | `on_tick` raises `InitializationError` when not `start`ed |

## Key Behavior Details

### A Single Successful Pull

```mermaid
sequenceDiagram
    participant H as InjectionTicker
    participant S as requests.Session
    participant G as InjectionTarget

    H->>S: GET {base_url}/api/pull_injection?session_id=...
    S-->>H: 200 + {"tasks": {...}, "terminations": [...]}
    H->>G: inject_tasks(payload.get("tasks", {}))
    H->>G: inject_terminations(payload.get("terminations", []))
```

- **URL**: `f"{base_url}/api/pull_injection"`.
- **Query parameters**: only `{"session_id": session_id}`; the test asserts `params["session_id"] == "g1"`.
- **Timeout**: the module constant `_PULL_TIMEOUT = 3.0`, which `FakeSession.get` records as the third element (the test uses `_timeout` as a placeholder and does not assert a specific value).
- **Injection order**: `inject_tasks` first, `inject_terminations` second. If task injection raises, terminations are not executed — `test_injection_handler_propagates_inject_failure` asserts `target.terminations == []`, and `pytest.raises(RuntimeError, match="unknown node")` confirms the original exception was not wrapped.
- **Default keys**: when the payload is missing, the default empty values of `.get("tasks", {})` and `.get("terminations", [])` are used.

### Pull Failure

- When `FakeFailResponse.ok is False`, the handler raises `ReporterError("Failed to pull task injection: 500")` before calling `json()`.
- The test asserts `target.tasks == []` and `target.terminations == []`, i.e. the failure path never produces a partial injection.

### Tick Scaling

`InjectionTicker.tick_period = 5`, and the base class `Ticker.should_tick` uses `(event.seq - 1) % tick_period == 0`:

| seq | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|-----|---|---|---|---|---|---|---|---|---|----|----|
| Hit | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |

When running on a 1-second base period, this is equivalent to pulling once every 5 seconds. The test directly iterates over `range(1, 12)` calling `should_tick(make_event(seq))`, without starting a clock.

### Session Lifecycle

- `start()` creates a `requests.Session` only when `_session is None`, so repeated calls do not create it again.
- `stop()` closes the session and sets it back to `None`; repeated calls are safe.
- When the session is missing (not `start`ed or already `stop`ped), `on_tick` raises `InitializationError("injection session is not initialized")` and never attempts a network request.

## How to Run

```bash
# Run all
uv run pytest tests/reporter/test_inject.py -v

# Failure paths only
uv run pytest tests/reporter/test_inject.py -k "failure or propagates" -v

# Lifecycle only
uv run pytest tests/reporter/test_inject.py -k "start or stop" -v
```

## Notes

- All network interaction is replaced by `FakeSession`, so no real HTTP requests are made and running this single file should take well under 1 second.
- `InjectionTicker` owns the session itself, so callers no longer need to manage the `requests.Session`; the tests observe creation / closing behavior by replacing the module-level `requests.Session`.
- `FakeTarget` records the complete object of each injection, so `target.tasks == [{"StageA": [1, 2]}]` simultaneously verifies "injected only once" and "payload passed through unchanged".
- The related implementation is in `src/celestialflow/reporter/core_inject.py`; for the semantics, see `docs/zh-CN/src/reporter/core_inject.md`.
