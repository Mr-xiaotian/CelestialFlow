# src/celestialflow/assembly/__init__.py

> 📅 Last Updated: 2026/11/26

`assembly` is CelestialFlow's **runtime resource assembly module**. It centrally creates, registers, starts, and reclaims the observers, background persistence and push channels, and tick clock required by a single run, avoiding `TaskGraph.run()` and `TaskExecutor.run()` each re-implementing lifecycle management.

The module only re-exports two public entry points from `core_run.py`:

- `run_local_resources`: local run (no reporting);
- `run_reporting_resources`: run with remote reporting.

Both are `contextmanager`s: they complete resource assembly when entering the `with` block and perform teardown in a fixed order when exiting. The context **does not produce a value** (`yield None`).

> The package-level `__init__.py` only exports these two functions; `assembly` is not re-exported by `celestialflow/__init__.py`, so import it from `celestialflow.assembly` when needed.

## Exported Symbols

```python
__all__ = [
    "run_local_resources",
    "run_reporting_resources",
]
```

| Exported Symbol | Source | Description |
|---------|------|------|
| `run_local_resources` | `core_run.py` | Local resource context: metrics, lifecycle, log + tick clock; no reporting or task injection involved |
| `run_reporting_resources` | `core_run.py` | Reporting resource context: adds `PushObserver`, `SnapshotTicker`, `InjectionTicker` on top of the local resources |

## Assembly Scope

| Resource | `run_local_resources` | `run_reporting_resources` |
|------|:---------------------:|:-------------------------:|
| `MetricsObserver` (metrics write model) | ✅ Created and registered internally | ✅ Created and registered internally |
| `LifecycleObserver` | ✅ | ✅ |
| `LogObserver` | ✅ | ✅ |
| `PushObserver` | ❌ | ✅ |
| `SnapshotTicker` | ❌ | ✅ Registered into `tickers` |
| `InjectionTicker` (together with `InjectionTarget`) | ❌ | ✅ Registered into `tickers` |
| `TickClock` | ✅ | ✅ |

> `MetricsObserver` is a **write-only model**: it is registered into the `ObserverHub` passed by the caller and driven by node events for counting; its read-only view is passed to `LogObserver` and `PushObserver` for log aggregation and status snapshots.

## Structural Relationships

```mermaid
flowchart TD
    subgraph Entry["assembly entries"]
        RL["run_local_resources<br/>local context"]
        RR["run_reporting_resources<br/>reporting context"]
    end

    subgraph Common["Common part (shared by both entries)"]
        M["MetricsObserver<br/>metrics write model"]
        L["LifecycleObserver<br/>SQLite lifecycle"]
        G["LogObserver<br/>text logs"]
        C["TickClock<br/>clock (single time source)"]
    end

    subgraph Report["Reporting chain (reporting entry only)"]
        PO["PushObserver<br/>events to push records"]
        ST["SnapshotTicker<br/>per-tick snapshot"]
        IT["InjectionTicker<br/>per-tick injection pull"]
        IH["InjectionTarget<br/>task graph"]
    end

    RL --> M
    RL --> L
    RL --> G
    RL --> C
    RR --> M
    RR --> L
    RR --> G
    RR --> C
    RR --> Report

    ST -->|push_snapshot| PO
    IT -->|inject_tasks / inject_terminations| IH
    C -->|drive| ST
    C -->|drive| IT
```

## Usage Examples

```python
from celestialflow.assembly import run_local_resources, run_reporting_resources
from celestialflow.observer import ObserverHub
from celestialflow.runtime import ReportConfig
from celestialflow.ticker import TickHub

# 1. Local run: no reporting, no network IO
with run_local_resources(
    ObserverHub(),
    TickHub(),
    log_level="info",
    interval=1.0,
):
    print("Local runtime resources started")

# 2. Enable reporting: requires a reporting service on 127.0.0.1:5005
class DemoGraph:
    def inject_tasks(self, tasks) -> None:
        print("inject tasks:", list(tasks))

    def inject_terminations(self, nodes) -> None:
        print("inject terminations:", list(nodes))


with run_reporting_resources(
    ObserverHub(),
    TickHub(),
    DemoGraph(),
    log_level="debug",
    interval=1.0,
    report=ReportConfig("http://127.0.0.1:5005"),
):
    print("Runtime resources with reporting started")
```

After running, the following are generated in the current working directory:

- `lifecycles/<date>/flow_lifecycle(<time>).sqlite3`
- `logs/flow_log(<date>).log`

## Notes

1. **Every entry appends observers**: `MetricsObserver`, `LifecycleObserver`, `LogObserver` (and `PushObserver` for the reporting entry) are all newly created by the entry and `add_observer()`-ed to the passed hub. Do not enter the context repeatedly on the same hub, otherwise duplicate counting and duplicate writes will occur.
2. **`log_level` is normalized first**: case-insensitive, leading/trailing whitespace removed; an invalid level throws `InvalidOptionError`, and a non-string throws `ConfigurationError`.
3. **`interval` must be positive**: validated at `TickClock` construction; `<= 0` throws `ConfigurationError`.
4. **Only the reporting entry handles reporting**: `run_local_resources` does not accept `report` or `injection_target`; standalone nodes and local graph runs do not participate in remote reporting or task injection.
5. **The context does not produce a db_path**: When you need the lifecycle database path, retrieve the observer via `observers.find(LifecycleObserver)` and read its `db_path`.
6. **The teardown order is fixed**: `clock.stop()` → `tickers.stop()` → `observers.stop()`; see [`core_run.md`](./core_run.md) for details.
