# src/celestialflow/reporter/__init__.py

> 📅 Last Updated: 2026/11/26

`reporter` is CelestialFlow's **remote reporting and task injection module**. It pushes the framework's internal observation events, metric snapshots, and failure information to a remote service, and pulls tasks and termination signals pending injection from the remote service on each tick.

The module consists of four parts:

| File | Role |
|------|------|
| [`core_push.py`](./core_push.md) | `PushRecord` and its four record kinds, `PushSpout`, `NullPushSpout`, `PushInlet`, `PushObserver`: event / snapshot → HTTP push |
| [`core_snapshot.py`](./core_snapshot.md) | `SnapshotSink`, `SnapshotTicker`: read metrics per tick and produce periodic snapshots |
| [`core_inject.py`](./core_inject.md) | `InjectionTarget`, `InjectionTicker`: pull remote injections per tick |
| [`util_snapshot.py`](./util_snapshot.md) | `to_status_snapshot()`: a pure projection function from `NodeMetrics` to the status push payload |

## Exported Symbols

```python
__all__ = [
    "GraphEndRecord",
    "GraphStartRecord",
    "InjectionTarget",
    "InjectionTicker",
    "NullPushSpout",
    "PushInlet",
    "PushObserver",
    "PushRecord",
    "PushSpout",
    "SnapshotRecord",
    "SnapshotTicker",
    "TaskFailRecord",
]
```

| Exported Symbol | Source | Description |
|---------|------|------|
| `GraphStartRecord` | `core_push.py` | Graph metadata push record |
| `GraphEndRecord` | `core_push.py` | Session shutdown record; carries no fields |
| `TaskFailRecord` | `core_push.py` | Task failure push record |
| `SnapshotRecord` | `core_push.py` | Graph-level status snapshot push record |
| `PushRecord` | `core_push.py` | Union type of the four record kinds |
| `PushSpout` | `core_push.py` | Background-thread spout that calls the corresponding HTTP endpoint by record kind |
| `NullPushSpout` | `core_push.py` | Null push spout that discards records right after consuming them |
| `PushInlet` | `core_push.py` | Push record inlet; sends records into the bound spout |
| `PushObserver` | `core_push.py` | Reporting facade: event / snapshot → record, and manages spout start/stop |
| `SnapshotTicker` | `core_snapshot.py` | Produces and pushes periodic status snapshots per tick |
| `InjectionTarget` | `core_inject.py` | Injection target protocol, requiring only `inject_tasks()` and `inject_terminations()` |
| `InjectionTicker` | `core_inject.py` | Pulls tasks and termination signals from `/api/pull_injection` per tick |

> `SnapshotSink` (the protocol in `core_snapshot.py`) and `to_status_snapshot()` (`util_snapshot.py`) are not re-exported by the package-level `__init__.py`; when needed, import them from `celestialflow.reporter.core_snapshot` / `celestialflow.reporter.util_snapshot` respectively.

## Data Flow

```mermaid
flowchart LR
    subgraph Obs["observer event source"]
        E["GraphStartEvent<br/>GraphEndEvent<br/>TaskFailEvent"]
    end

    subgraph Tick["ticker time source"]
        C["TickClock<br/>base interval"]
        HB["TickHub"]
        ST["SnapshotTicker<br/>tick_period=1"]
        IT["InjectionTicker<br/>tick_period=5"]
    end

    subgraph Rep["reporter"]
        PO["PushObserver<br/>on_event / push_snapshot"]
        PI["PushInlet"]
        PS["PushSpout<br/>background thread"]
        NS["NullPushSpout<br/>discards records"]
    end

    subgraph Remote["remote service"]
        A1["POST /api/push_graph_meta"]
        A2["POST /api/push_error"]
        A3["POST /api/push_snapshot"]
        A4["POST /api/shutdown_session"]
        A5["GET /api/pull_injection"]
    end

    E --> PO
    C --> HB
    HB --> ST
    HB --> IT
    ST -->|push_snapshot| PO
    PO --> PI
    PI --> PS
    PI -.-> NS
    PS --> A1
    PS --> A2
    PS --> A3
    PS --> A4
    IT --> A5
    IT -->|tasks / terminations| G["InjectionTarget<br/>usually TaskGraph"]
```

On `GraphEndEvent`, `PushObserver` first enqueues the final-state snapshot and then the shutdown notification; periodic snapshots are pushed by `SnapshotTicker` actively calling `push_snapshot()`, and both paths share the same `PushInlet` / `PushSpout`.

## Endpoint Overview

| Method | Endpoint | Trigger Source | Main Payload |
|------|------|---------|---------|
| `POST` | `/api/push_graph_meta` | `GraphStartEvent` → `PushObserver` | Session ID, graph name, graph mode, start time, whether DAG, nodes, edges, source nodes, node metadata |
| `POST` | `/api/push_error` | `TaskFailEvent` → `PushObserver` | Session ID, `event_id`, node, task payload, exception type, exception message, timestamp |
| `POST` | `/api/push_snapshot` | Periodic call by `SnapshotTicker`, or final-state supplementary push on `GraphEndEvent` | Session ID, node status snapshot, send time |
| `POST` | `/api/shutdown_session` | `GraphEndEvent` → `PushObserver` | Session ID only; the server marks the session as finished based on it |
| `GET` | `/api/pull_injection` | `InjectionTicker.on_tick()` | Query parameter `session_id`; the response contains `tasks` and `terminations` |

## Usage Example

### Offline Inspection of Push Records

The example below uses the record types and `NullPushSpout` directly and establishes no HTTP session:

```python
from celestialflow.reporter import (
    GraphStartRecord,
    NullPushSpout,
    PushInlet,
    SnapshotRecord,
)


class PrintSpout(NullPushSpout):
    def _handle_record(self, record) -> None:
        print(type(record).__name__)


spout = PrintSpout()
inlet = PushInlet().bind_spout(spout)
spout.start()
try:
    inlet.send(
        GraphStartRecord(
            graph="Demo",
            graph_mode="thread",
            start_time=0.0,
            is_dag=True,
            nodes=["A"],
            edges={"A": []},
            source_nodes=["A"],
            node_meta={"A": {}},
        )
    )
    inlet.send(SnapshotRecord(snapshot={"A": {"status": 2}}))
finally:
    spout.stop()
```

### Automatic Wiring by the Graph Run Entry

Production code usually does not need manual assembly: `TaskGraph.run(..., report=ReportConfig(...))` creates `PushObserver`, `SnapshotTicker`, and `InjectionTicker` through `assembly.run_reporting_resources()`, and drives the tick hub registered into the graph's own `tickers` with a `TickClock`:

```python
from celestialflow import ReportConfig, TaskExecutor, TaskGraph


def double(x: int) -> int:
    return x * 2


graph = TaskGraph(name="ReportedGraph")
worker = TaskExecutor("Worker", func=double)
graph.set_nodes([worker])

config = ReportConfig("http://127.0.0.1:5005")
graph.run({worker.get_name(): [1, 2, 3]}, report=config)
```

> The example assumes a working reporting service at `127.0.0.1:5005`; a failed single push only prints a traceback and discards the record, without interrupting the graph run. `run_async()` also accepts `report`.

## Notes

1. **Push failures are not fatal**: the background thread of `PushSpout` catches the push exception of a single record and prints the traceback; that record is discarded and the thread keeps consuming subsequent records.
2. **The session identifier is opaque**: `assembly` generates `session_id` with `uuid4().hex` and uses it for pushing, shutdown notification, and injection pulling alike; callers need not care about its format.
3. **Order of the final-state snapshot and the shutdown notification is fixed**: both are enqueued consecutively by the same `PushObserver` on `GraphEndEvent`, so the final-state snapshot is always sent first.
4. **Injection session is self-managed**: `InjectionTicker` opens the HTTP session in `start()` and closes it in `stop()`; callers need not manage it.
5. **Not exported through the package root**: `from celestialflow import PushInlet` fails; import from `celestialflow.reporter` or its concrete submodules.
6. **Graph-level assembly only**: only `run_reporting_resources()` (triggered by a graph run with `report=`) assembles reporting and injection; standalone nodes and graphs without reporting enabled produce no remote communication.
