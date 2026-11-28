# src/celestialflow/assembly/core_run.py

> 📅 Last Updated: 2026/11/26

`core_run.py` implements two runtime resource assembly contexts, split by "whether remote reporting is enabled":

- `run_local_resources`: the local run (no reporting) entry. Internally creates and registers the metrics observer, assembles the `lifecycle` / `log` observers, and drives the caller-provided tick hub with the clock. Both standalone `TaskExecutor` runs and `TaskGraph` runs with `report=None` go through here.
- `run_reporting_resources`: the entry with remote reporting. Adds a `PushObserver` on top of the local resources, registers the status snapshot ticker and the task injection ticker into the tick hub, and uses the caller-provided `injection_target` as the landing point for remote injection.

Both entries are `@contextmanager`s: they start the observers / tickers / clock on entry and reclaim them in a fixed reverse order on exit, with **`yield None` (the lifecycle database path is no longer produced)**.

## Public Functions

```python
@contextmanager
def run_reporting_resources(
    observers: ObserverHub,
    tickers: TickHub,
    injection_target: InjectionTarget,
    *,
    log_level: str,
    interval: float,
    report: ReportConfig,
) -> Generator[None, None, None]: ...


@contextmanager
def run_local_resources(
    observers: ObserverHub,
    tickers: TickHub,
    *,
    log_level: str,
    interval: float,
) -> Generator[None, None, None]: ...
```

### Parameter Description

| Parameter | Applicable Entry | Type | Description |
|------|---------|------|------|
| `observers` | Both | `ObserverHub` | The run subject's own observer hub; the entry appends the metrics, persistence, and reporting observers to it |
| `tickers` | Both | `TickHub` | The run subject's own tick hub; the entry uses it as the clock root and, in reporting mode, registers two tickers into it |
| `injection_target` | Reporting entry | `InjectionTarget` | Task injection target, usually `TaskGraph` itself; must implement `inject_tasks()` and `inject_terminations()` |
| `log_level` | Both | `str` | Filter level of `LogObserver`; normalized to uppercase by `normalize_log_level()` on entry |
| `interval` | Both | `float` | Clock base period (seconds); each ticker scales its actual period by its own `tick_period` |
| `report` | Reporting entry | `ReportConfig` | Remote reporting configuration (required, no default); the address comes from `report.url` |

> `log_level` / `interval` / `report` are all **keyword parameters without default values**. The defaults are supplied by the upper-level run entries: `TaskGraph.run()` / `run_async()` / `restore_db()` and `BaseTaskNode.run()` / `run_async()` / `restore()` all use `DEFAULT_LOG_LEVEL` and `DEFAULT_TICK_INTERVAL` as their own parameter defaults and pass them down explicitly.

### Return Value and Exceptions

- The context does not produce a value (`with ...:` without `as`); obtain the lifecycle database path via `observers.find(LifecycleObserver)`.
- `InvalidOptionError`: `log_level` is not in the allowed set of `LEVEL_DICT`.
- `ConfigurationError`: `log_level` is not a string (thrown by `normalize_log_level()`), or `interval <= 0` (thrown at `TickClock` construction).
- Exceptions thrown inside the context body continue to propagate outward after resource reclamation completes.

## Assembly Content

| Resource | `run_local_resources` | `run_reporting_resources` |
|------|:---------------------:|:-------------------------:|
| `MetricsObserver` (metrics write model, created and registered internally) | ✅ | ✅ |
| `LifecycleObserver` | ✅ | ✅ |
| `LogObserver(metrics, log_level)` | ✅ | ✅ |
| `PushObserver(session_id, report.url, metrics)` | ❌ | ✅ |
| `SnapshotTicker(metrics, push)` | ❌ | ✅ Registered into `tickers` |
| `InjectionTicker(report.url, session_id, injection_target)` | ❌ | ✅ Registered into `tickers` |
| `TickClock(interval, tickers)` | ✅ | ✅ |

Neither entry directly manipulates `LifecycleSpout` / `LogSpout` / `LogInlet` / `PushInlet` / `PushSpout` anymore: these objects are encapsulated inside the `LifecycleObserver` / `LogObserver` / `PushObserver` facades, and the assembly layer only interacts with the observer facades.

## Startup Order

```mermaid
sequenceDiagram
    autonumber
    participant Caller as Caller
    participant R as run_*_resources
    participant Hub as ObserverHub
    participant TH as TickHub
    participant Clk as TickClock

    Caller->>R: Enter with (passing observers / tickers)
    R->>R: normalize_log_level(log_level)
    R->>R: Create MetricsObserver / LifecycleObserver / LogObserver
    opt Reporting entry
        R->>R: Generate session_id(uuid4().hex)<br/>Create PushObserver
        R->>TH: add_ticker(SnapshotTicker)
        R->>TH: add_ticker(InjectionTicker)
    end
    R->>Hub: add_observer(metrics / lifecycle / log [/ push])
    R->>R: clock = TickClock(interval, tickers)
    R->>Hub: observers.start()
    R->>TH: tickers.start()
    R->>Clk: clock.start()
    R-->>Caller: yield None
    Caller->>R: Exit with
    R->>Clk: clock.stop()
    R->>TH: tickers.stop()
    R->>Hub: observers.stop()
```

Registration order (identical for both): `MetricsObserver` → `LifecycleObserver` → `LogObserver` (the reporting entry additionally appends `PushObserver`). The metrics write model is registered first so that `LogObserver` and `PushObserver` can already read the latest counts when they read the metrics view.

The startup order is fixed as **observers → ticker resources → clock**: the clock starts last, ensuring that observers and all tickers are ready when the first beat arrives (tickers added at runtime via `TickHub.add_ticker` are also `start()`ed immediately when the hub is already running).

## Teardown Order

```mermaid
flowchart LR
    A["clock.stop()<br/>Stop producing new beats"] --> B["tickers.stop()<br/>Release each ticker's resources"]
    B --> C["observers.stop()<br/>Close lifecycle / log / push"]
```

| Order | Operation | Reason |
|:----:|------|------|
| 1 | `clock.stop()` | Cut off the time source first, to avoid producing further snapshots or injection requests during teardown |
| 2 | `tickers.stop()` | Stop the resources held by each ticker in reverse registration order (including tickers added dynamically at runtime); a single failure does not interrupt the remaining reclamation |
| 3 | `observers.stop()` | Stop all observers: close the lifecycle SQLite and log file, and let `PushObserver` drain its push queue before closing the HTTP session |

The three `try/finally` layers are nested level by level: even if `clock.stop()` throws, `tickers.stop()` and `observers.stop()` still run; conversely, if the `observers.start()` stage fails, the subsequent `finally` still stops the objects that were already created.

## Reporting Cadence

`TickClock` uses `interval` seconds as the base period, and a ticker's actual period is `interval * tick_period`:

| Ticker | `tick_period` | Actual period with default `interval=1.0` | Behavior |
|--------|:-------------:|:------------------------------:|------|
| `SnapshotTicker` | 1 (inherits the default) | 1 second | Reads whole-graph metrics and hands them to `PushObserver`, which asynchronously pushes the status snapshot |
| `InjectionTicker` | 5 | 5 seconds | GET `/api/pull_injection`, handing tasks and terminators to `injection_target` |

The final-state snapshot and session shutdown at graph end are pushed in order by `PushObserver` on `GraphEndEvent`, without relying on the ticker's next beat.

## Usage Examples

### Local Run (No Reporting)

```python
from celestialflow.assembly import run_local_resources
from celestialflow.observer import ObserverHub
from celestialflow.ticker import TickHub

hub = ObserverHub()
tickers = TickHub()

with run_local_resources(hub, tickers, log_level="info", interval=1.0):
    # The run subject (node or graph) executes here; events are dispatched via the hub to
    # MetricsObserver / LifecycleObserver / LogObserver
    pass
```

### Enabling Remote Reporting

```python
from collections.abc import Iterable, Mapping
from typing import Any

from celestialflow.assembly import run_reporting_resources
from celestialflow.observer import ObserverHub
from celestialflow.runtime import ReportConfig
from celestialflow.ticker import TickHub


class DemoGraph:
    """Minimal graph object satisfying the InjectionTarget protocol."""

    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None:
        print("Task injection:", {node: list(values) for node, values in tasks.items()})

    def inject_terminations(self, nodes) -> None:
        print("Terminator injection:", list(nodes))


# Assume a reporting service exists at 127.0.0.1:5005; when it is unavailable, push failures
# are only handled in the PushObserver background thread and will not interrupt task graph execution.
with run_reporting_resources(
    ObserverHub(),
    TickHub(),
    injection_target=DemoGraph(),
    log_level="debug",
    interval=1.0,
    report=ReportConfig("http://127.0.0.1:5005"),
):
    print("Graph executing...")
```

### Adding Tickers Dynamically at Runtime

```python
from celestialflow.assembly import run_local_resources
from celestialflow.observer import ObserverHub
from celestialflow.ticker import TickEvent, TickHub, Ticker


class Heartbeat(Ticker):
    tick_period = 3

    def on_tick(self, event: TickEvent) -> None:
        print(f"heartbeat seq={event.seq}")


tickers = TickHub()
with run_local_resources(ObserverHub(), tickers, log_level="info", interval=0.5):
    tickers.add_ticker(Heartbeat())  # The hub is already running, so adding starts it immediately
```

## Notes

1. **Do not enter the same hub repeatedly**: Each entry appends new metrics / lifecycle / log (and reporting) observers; repeated entry doubles the counts and duplicates logs.
2. **The reporting chain is assembled on demand**: Callers with `report=None` should use `run_local_resources`; in that case no `PushObserver`, `SnapshotTicker`, or `InjectionTicker` is created, and there is no network IO at all. Which entry to use is decided by `TaskGraph._run_resources()`.
3. **Standalone node runs have no injection target**: `run_local_resources` does not accept `injection_target`, so a standalone running node will not be injected with tasks remotely.
4. **Start ticker resources first, then the clock**: This ensures each ticker is ready when the first beat arrives.
5. **Teardown may throw exceptions**: `stop()` of a ticker / spout throws `RuntimeStateError` when its background thread does not exit on time; the remaining cleanup is then still carried out by the outer `finally`.
6. **The context does not produce a db_path**: The lifecycle database path is held by `LifecycleObserver`; obtain it via `find(...)` on the observer hub.
