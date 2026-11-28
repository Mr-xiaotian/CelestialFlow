# src/celestialflow/reporter/core_push.py

> 📅 Last Updated: 2026/11/26

`core_push.py` defines CelestialFlow's **push channel**: it represents graph start, graph end, task failure, and status snapshots as separate immutable records, and the background-thread `PushSpout` calls a different HTTP endpoint for each record kind; `PushObserver` acts as the facade that translates observation events into records and enqueues them.

## Core Objects

| Object | Type | Responsibility |
|------|------|------|
| `GraphStartRecord` | `frozen` + `slots` data class | Graph metadata push record |
| `GraphEndRecord` | `frozen` + `slots` data class | Session shutdown record; carries no fields |
| `TaskFailRecord` | `frozen` + `slots` data class | Task failure push record |
| `SnapshotRecord` | `frozen` + `slots` data class | Graph-level status snapshot push record |
| `PushRecord` | Type alias | Union type of the four record kinds |
| `PushSpout` | `BaseSpout` subclass | Consumes the queue in the background and pushes HTTP requests by record kind |
| `NullPushSpout` | `BaseSpout` subclass | Null implementation that discards records right after consuming them |
| `PushInlet` | `BaseInlet` subclass | Sends records into the bound spout queue |
| `PushObserver` | `Observer` subclass | Facade: event / snapshot → record, and manages spout start/stop |

## Record Types

```python
@dataclass(frozen=True, slots=True)
class GraphStartRecord:
    graph: str
    graph_mode: str
    start_time: float
    is_dag: bool
    nodes: list[str]
    edges: dict[str, list[str]]
    source_nodes: list[str]
    node_meta: dict[str, dict[str, Any]]


@dataclass(frozen=True, slots=True)
class GraphEndRecord: ...


@dataclass(frozen=True, slots=True)
class TaskFailRecord:
    event_id: int
    node: str
    task_json: Any
    error_type: str
    error_message: str
    ts: float


@dataclass(frozen=True, slots=True)
class SnapshotRecord:
    snapshot: dict[str, dict[str, Any]]


type PushRecord = GraphStartRecord | GraphEndRecord | TaskFailRecord | SnapshotRecord
```

| Record | Source | Description |
|------|------|------|
| `GraphStartRecord` | `GraphStartEvent` | Graph name, graph mode, start time, whether DAG, nodes, edges, source nodes, node metadata |
| `GraphEndRecord` | `GraphEndEvent` | Only represents "session shutdown"; the session identifier is attached uniformly by `PushSpout`, so the record itself has no fields |
| `TaskFailRecord` | `TaskFailEvent` | `task_json` is converted by `to_persisted_payload(event.task)`; `error_type` is the exception class name, `error_message` is `str(exception)`, `ts` is the current wall-clock time |
| `SnapshotRecord` | Periodic snapshot or final-state snapshot | Mapping from node names to status dictionaries |

## PushSpout

```python
class PushSpout(BaseSpout):
    def __init__(
        self,
        session_id: str,
        base_url: str,
        timeout: float = 3.0,
    ) -> None: ...
```

| Parameter | Description |
|------|------|
| `session_id` | Reporting session identifier, submitted with every record; the wire field name is `session_id` |
| `base_url` | Base address of the remote service, e.g. `http://127.0.0.1:5005` |
| `timeout` | Timeout of a single HTTP request in seconds, default `3.0` |

Lifecycle:

- `_before_start()`: creates the reused `requests.Session`;
- `_after_stop()`: closes and clears that session;
- If the spout is not started (`_session is None`), `_push()` returns immediately and the record is silently discarded.

### Push Dispatch Table

```mermaid
flowchart LR
    Q["PushRecord queue"] --> M{"isinstance match"}
    M -->|GraphStartRecord| A1["POST /api/push_graph_meta"]
    M -->|GraphEndRecord| A2["POST /api/shutdown_session"]
    M -->|TaskFailRecord| A3["POST /api/push_error"]
    M -->|SnapshotRecord| A4["POST /api/push_snapshot"]
    A1 -->|non-2xx| E["ReporterError"]
    A2 -->|non-2xx| E
    A3 -->|non-2xx| E
    A4 -->|non-2xx| E
```

| Record | Endpoint | Request Body Fields | Failure Exception |
|------|------|-----------|---------|
| `GraphStartRecord` | `/api/push_graph_meta` | `session_id`, `graph`, `graph_mode`, `start_time`, `is_dag`, `nodes`, `edges`, `source_nodes`, `node_meta` | `ReporterError("Failed to push graph meta: <status>")` |
| `GraphEndRecord` | `/api/shutdown_session` | `session_id` | `ReporterError("Failed to notify shutdown: <status>")` |
| `TaskFailRecord` | `/api/push_error` | `session_id`, `event_id`, `node`, `task_json`, `error_type`, `error_message`, `ts` | `ReporterError("Failed to push error: <status>")` |
| `SnapshotRecord` | `/api/push_snapshot` | `session_id`, `snapshot`, `timestamp` (the `time.time()` at send time) | `ReporterError("Failed to push snapshot: <status>")` |

> `ReporterError` is caught by the background loop of `BaseSpout` and printed with a traceback; it does **not** terminate the thread. That record is discarded and subsequent records keep being pushed.

## NullPushSpout

`NullPushSpout` is the null implementation of `PushSpout`: `_handle_record()` simply `return None`, establishes no HTTP session, and sends no request. It is used in scenarios that need only "enqueue semantics" without the network (for example tests or placeholders).

```python
class NullPushSpout(BaseSpout):
    def _handle_record(self, _record: PushRecord) -> None:
        return None
```

## PushInlet

`PushInlet` inherits only `BaseInlet`:

- binds a push spout via `bind_spout(spout)`;
- `send(record)` sends one `PushRecord` into the spout queue;
- it is not responsible for event translation — the mapping from events to records is done by `PushObserver`.

## PushObserver

```python
class PushObserver(Observer):
    def __init__(
        self,
        session_id: str,
        base_url: str,
        metrics_view: MetricsView,
        timeout: float = 3.0,
    ) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_event(self, event: Event) -> None: ...
    def push_snapshot(self, snapshot: dict[str, dict[str, Any]]) -> None: ...
```

| Parameter | Description |
|------|------|
| `session_id` | Reporting session identifier, submitted to the server along with each record |
| `base_url` | Base address of the remote service |
| `metrics_view` | Read-only view of the metrics, used to supplement the final-state snapshot when the graph ends |
| `timeout` | Timeout of a single push request in seconds, default `3.0` |

The constructor creates `PushSpout` and binds `PushInlet`; `start()` / `stop()` are forwarded directly to the spout.

### Event Mapping

| Event | Generated Record | Description |
|------|-----------|------|
| `GraphStartEvent` | `GraphStartRecord` | Graph metadata, nodes/edges/source nodes, node metadata |
| `GraphEndEvent` | `SnapshotRecord` → `GraphEndRecord` | Pushes the final-state snapshot first, then notifies session shutdown; after receiving the shutdown the server marks the session as finished, but session data and the error store are kept |
| `TaskFailEvent` | `TaskFailRecord` | Failed task information and exception summary |
| Other events | None | `case _: pass`, silently ignored |

> Both records of `GraphEndEvent` are enqueued consecutively **within the same handler**, so the final-state snapshot is always sent before `shutdown_session`, independent of observer registration order.

### For Ticker Use

`push_snapshot(snapshot)` does not depend on observer events; it is called per tick by `SnapshotTicker`: it wraps the snapshot into a `SnapshotRecord` and enqueues it, performing no network IO.

## Usage Example

### Handling Events Through `PushObserver`

When not `start()`ed, no network request is issued and records stay in the queue, so they can be inspected offline:

```python
from celestialflow.observer import GraphEndEvent, GraphStartEvent, MetricsObserver
from celestialflow.reporter import PushObserver

metrics = MetricsObserver()
observer = PushObserver(
    session_id="demo-session",
    base_url="http://127.0.0.1:5005",
    metrics_view=metrics,
)

observer.on_event(
    GraphStartEvent(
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
observer.on_event(GraphEndEvent(graph="Demo", end_time=1.0, elapsed=1.0))

queue = observer._spout.get_queue()  # for demonstration/testing only; production code should not access internal fields
print(type(queue.get()).__name__)    # GraphStartRecord
print(type(queue.get()).__name__)    # SnapshotRecord
print(type(queue.get()).__name__)    # GraphEndRecord
```

### Using Records Directly with `NullPushSpout`

```python
from celestialflow.reporter import (
    GraphStartRecord,
    NullPushSpout,
    PushInlet,
    SnapshotRecord,
    TaskFailRecord,
)


class PrintSpout(NullPushSpout):
    """Prints the record type but sends no HTTP request."""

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
    inlet.send(
        TaskFailRecord(
            event_id=2,
            node="A",
            task_json=1,
            error_type="ValueError",
            error_message="bad value",
            ts=1.0,
        )
    )
    inlet.send(SnapshotRecord(snapshot={"A": {"status": 2}}))
finally:
    spout.stop()
```

Output (same order as enqueueing):

```text
GraphStartRecord
TaskFailRecord
SnapshotRecord
```

## Notes

1. **Records are immutable**: all records are `frozen=True, slots=True` data classes and cannot be modified after construction; the sending thread only reads them.
2. **Failed pushes lose records**: there is currently no retry queue; a single failure only prints a traceback and discards the record.
3. **The session is managed by the spout**: `PushSpout` creates the `requests.Session` on `start()` and closes it on `stop()`; callers must not reuse its internal session.
4. **Record order is queue order**: `BaseSpout.stop()` puts the termination signal at the tail of the queue, so records enqueued before calling `stop()` are fully processed first.
5. **`push_snapshot` performs no network IO**: it only wraps the snapshot into a `SnapshotRecord` and enqueues it; the actual sending is done in the `PushSpout` background thread.
6. **Graph-end order is fixed**: the final-state snapshot and the shutdown notification are enqueued consecutively by the same `PushObserver`, so the order does not depend on the observer registration order of `assembly`.
