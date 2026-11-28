# src/celestialflow/reporter/core_inject.py

> 📅 Last Updated: 2026/11/26

`core_inject.py` implements **remote task injection**: `InjectionTicker` acts as a tick ticker and pulls tasks and termination signals pending injection from the remote service every fixed number of ticks, handing them to an `InjectionTarget` (usually a `TaskGraph`).

The handler owns its HTTP session: it is created in `start()` and closed in `stop()`, so callers need not manage it.

## Core Objects

| Object | Type | Responsibility |
|------|------|------|
| `InjectionTarget` | `Protocol` | Minimal interface of an injection target: only two injection methods are required |
| `InjectionTicker` | `Ticker` subclass | Performs a GET on the injection endpoint every `tick_period=5` ticks and calls the target |
| `_PULL_TIMEOUT` | Module constant | Timeout of a single pull, `3.0` seconds |

## InjectionTarget

```python
class InjectionTarget(Protocol):
    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None: ...

    def inject_terminations(self, nodes: Sequence[str]) -> None: ...
```

| Method | Parameter | Description |
|------|------|------|
| `inject_tasks` | `Mapping[str, Iterable[Any]]` | Mapping from node names to task iterables; each value should be iterated only once |
| `inject_terminations` | `Sequence[str]` | Sequence of node names that need a termination signal injected |

> This protocol deliberately exposes only injection semantics, not node containers or persistence details, decoupling the reporting module from the graph structure. `TaskGraph` happens to implement these two methods, so it can be used directly as the `target`.

## InjectionTicker

```python
class InjectionTicker(Ticker):
    tick_period: int = 5

    def __init__(
        self,
        base_url: str,
        session_id: str,
        target: InjectionTarget,
    ) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
```

| Parameter | Description |
|------|------|
| `base_url` | Base address of the remote service, e.g. `http://127.0.0.1:5005` |
| `session_id` | Reporting session identifier, submitted as the `session_id` query parameter |
| `target` | Injection target, usually the task graph |

### Lifecycle

| Method | Behavior |
|------|------|
| `start()` | Creates the `requests.Session`; does not create it again if it already exists (idempotent) |
| `stop()` | Closes the session and clears it; returns immediately when it was never created (idempotent) |
| `on_tick(event)` | Pulls and injects using the current session; raises `InitializationError` when the session does not exist |

> `TickHub.start()` calls `start()` before the clock starts, so the session is ready by the time the first tick arrives; `TickHub.stop()` calls `stop()` in reverse order to close the session.

### Tick Scaling

`tick_period = 5` means "run once every 5 ticks". The actual period is determined by the base interval of `TickClock`:

| `TickClock.interval` | Actual Pull Period |
|:--------------------:|:------------:|
| `1.0` seconds (default) | 5 seconds |
| `0.5` seconds | 2.5 seconds |
| `2.0` seconds | 10 seconds |

The filter uses `Ticker.should_tick()`: `(seq - 1) % tick_period == 0`, so ticks 1, 6, 11… hit (the phase is anchored at `seq == 1`).

### Single-Tick Flow

```mermaid
sequenceDiagram
    autonumber
    participant C as TickClock / TickHub
    participant T as InjectionTicker
    participant S as requests.Session
    participant R as Remote service
    participant G as InjectionTarget

    C->>T: on_tick(event)
    alt session not initialized
        T-->>C: raise InitializationError
    else already started
        T->>S: get(base_url + "/api/pull_injection", params={session_id}, timeout=3.0)
        S->>R: GET /api/pull_injection?session_id=...
        R-->>S: JSON {tasks, terminations}
        S-->>T: Response
        alt not res.ok
            T-->>C: raise ReporterError
        else res.ok
            T->>T: payload = res.json()
            T->>G: inject_tasks(payload.get("tasks", {}))
            T->>G: inject_terminations(payload.get("terminations", []))
        end
    end
```

### Expected Response Structure

```json
{
  "tasks": {
    "A": [1, 2, 3],
    "B": ["x"]
  },
  "terminations": ["A"]
}
```

- `tasks`: defaults to `{}`;
- `terminations`: defaults to `[]`;
- Both keys are decided by the server; the handler only extracts them and hands them to the target as-is.

### Exception Semantics

| Situation | Behavior |
|------|------|
| The handler has not been `start()`ed yet | Raises `InitializationError("injection session is not initialized")` |
| HTTP response is not 2xx | Raises `ReporterError("Failed to pull task injection: <status>")` |
| Connection failure / timeout | The `requests` exception itself is raised as-is |
| `inject_tasks()` raises | The exception is raised as-is, and `inject_terminations()` is **not** executed |
| Handler raises | Caught by the owning `TickHub` and handed to `handle_exception()` (prints a traceback by default); subsequent ticks continue |

> The handler itself has no retry or deduplication logic: a failed pull only affects the current tick, and the next tick requests again. The server should make the injection endpoint idempotent per `session_id`, or handle duplicate deliveries itself.

## Usage Example

The example below replaces the HTTP session and the graph with minimal stubs to demonstrate one pull and injection. The example assigns a test stub to the internal session purely for offline demonstration; in production the real session is created by `start()`:

```python
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from celestialflow.reporter import InjectionTicker
from celestialflow.ticker import TickEvent


class StubResponse:
    ok = True
    status_code = 200

    def json(self) -> dict[str, Any]:
        return {
            "tasks": {"A": [1, 2]},
            "terminations": ["A"],
        }


class StubSession:
    def get(self, url, params=None, timeout=None):
        print("GET", url, params, timeout)
        return StubResponse()


class DemoGraph:
    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None:
        print("tasks:", {node: list(values) for node, values in tasks.items()})

    def inject_terminations(self, nodes: Sequence[str]) -> None:
        print("terminations:", list(nodes))


ticker = InjectionTicker(
    base_url="http://127.0.0.1:5005",
    session_id="session-1",
    target=DemoGraph(),
)
ticker._session = StubSession()  # offline demo only; production uses ticker.start()

# seq=5 hits the tick of tick_period=5
ticker.on_tick(TickEvent(seq=5, fired_at=4.0, wall_time=0.0))
```

Output:

```text
GET http://127.0.0.1:5005/api/pull_injection {'session_id': 'session-1'} 3.0
tasks: {'A': [1, 2]}
terminations: ['A']
```

## Notes

1. **Session is self-managed**: `InjectionTicker` creates the session in `start()` and closes it in `stop()`; callers must not pass in or close a session.
2. **The `event` parameter is unused**: the trigger rhythm of `on_tick(event)` is fully controlled by `tick_period`; the handler does not read any field of `TickEvent`.
3. **The `inject_tasks` parameter type of `target` is `Mapping[str, Iterable[Any]]`**: values may be any iterable such as a range, a generator, or a list, but are consumed only once.
4. **Injection failures are not rolled back automatically**: if `inject_tasks()` raises after partially injecting, the already-injected tasks remain in the graph; this is the semantics of the target object itself and the handler does not intervene.
5. **Graph level only**: `run_local_resources()` (standalone nodes, graphs without reporting enabled) does not assemble the injection ticker; only `run_reporting_resources()` creates it.
