# src/celestialflow/persist/__init__.py

> 📅 Last Updated: 2026/11/26

The `persist` module is CelestialFlow's **persistence module**, providing the recording, writing, and querying of task Lifecycle and runtime Logs.

The module uses a three-layer "**observer + inlet + listener**" structure:

- `LifecycleObserver` / `LogObserver` are `Observer` subclasses that consume observed events and translate them into records, and are also responsible for starting/stopping spouts and exposing paths;
- `LifecycleInlet` / `LogInlet` inherit only from `BaseInlet`, providing `send(record)` to put records into the queue of a bound spout;
- `LifecycleSpout` / `LogSpout` take records from the queues in background threads and persist them to disk.

## Exported Symbols

The module-level `__all__` exports the following in full:

```python
__all__ = [
    "InsertRecord",
    "LifecycleInlet",
    "LifecycleObserver",
    "LifecycleRecord",
    "LifecycleSpout",
    "LogInlet",
    "LogObserver",
    "LogRecord",
    "LogSpout",
    "PromoteFailedRecord",
    "PromoteSkippedRecord",
    "PromoteSuccessRecord",
    "UpdateRetryRecord",
]
```

| Exported Symbol | Source Module | Description |
|---------|---------|------|
| `LifecycleObserver` | `core_lifecycle` | Lifecycle observer (facade) that translates events into lifecycle records, manages spout start/stop, and exposes `db_path` |
| `LifecycleInlet` | `core_lifecycle` | Lifecycle record inlet; `send(record)` delivers to the bound spout |
| `LifecycleSpout` | `core_lifecycle` | Lifecycle listener that writes records to SQLite in a background thread |
| `LifecycleRecord` | `core_lifecycle` | Union type of lifecycle records (a `type` alias for seven kinds: `InsertRecord`, the three promote records, `UpdateRetryRecord`, and the two termination-signal event records) |
| `InsertRecord` | `core_lifecycle` | The pending record written when a new task enters a node |
| `PromoteSuccessRecord` | `core_lifecycle` | Promote a pending record to `success` and write the result |
| `PromoteFailedRecord` | `core_lifecycle` | Promote a pending record to `failed` |
| `PromoteSkippedRecord` | `core_lifecycle` | Promote a pending record to `skipped` |
| `UpdateRetryRecord` | `core_lifecycle` | Update a pending record's retry count and latest error |
| `LogObserver` | `core_log` | Log observer (facade) that translates events into log records, manages spout start/stop, and exposes `log_path` |
| `LogInlet` | `core_log` | Log record inlet; `send(record)` delivers to the bound spout |
| `LogSpout` | `core_log` | Log listener that writes logs to text files under the `logs/` directory |
| `LogRecord` | `core_log` | A single log record (`timestamp` / `level` / `message`) |

> The module `__init__` only exports symbols from `core_*` files; the utility functions `util_payload` / `util_sqlite` / `util_render` are not exported here and must be imported from the corresponding modules as needed.

## File Descriptions

1. **core_lifecycle.py** (`LifecycleObserver` / `LifecycleInlet` / `LifecycleSpout` / record types)
   - **Purpose**: Persistence of task lifecycle, recording both the task's pending / success / failed / skipped states and retry information, as well as the immutable event ledger and event lineage.
   - **Write method**: `LifecycleObserver.on_event()` constructs a `LifecycleRecord` dataclass according to the event type and enqueues it via `LifecycleInlet.send()`; `LifecycleSpout._handle_record()` first writes the `events` / `event_parents` event ledger according to the record type, and then updates the `status` state snapshot.
   - **Storage format**: SQLite database (WAL mode), files located under the `lifecycles/` directory; contains three tables: `status` (current state), `events` (event ledger), and `event_parents` (parent-edge lineage).

2. **core_log.py** (`LogObserver` / `LogInlet` / `LogSpout` / `LogRecord`)
   - **Purpose**: Runtime log collection and persistence.
   - **Write method**: `LogObserver.on_event()` handles graph / node / task / termination-signal events and generates `LogRecord`s, writes node summaries based on `metrics_view`, and then enqueues them via `LogInlet.send()`; `LogSpout` writes logs to text files under the `logs/` directory.
   - **Log format**: Each line contains `timestamp level message`.

3. **util_payload.py**
   - **Purpose**: Recursively converts task data into JSON-friendly persisted structures.
   - **Key function**: `to_persisted_payload(task)` — passes through basic types, recursively converts containers, and degrades other types to `str()`.

4. **util_sqlite.py**
   - **Purpose**: Utility for SQLite database connection management, state snapshot read/write, and event ledger read/write.
   - **Key functions**: `connect_db`, `normalize_record` / `row_to_record_dict`, `normalize_event_record` / `row_to_event_dict`, `insert_record`, `insert_event`, `insert_event_parents`, `promote_record_to_{success,skipped,failed}_by_input_event_id`, `update_retry_by_input_event_id`, `delete_record_by_input_event_id`, `load_event_record`, `load_event_parent_ids`, `load_tasks_grouped_by_node`, `load_task_{error,result}_records`. Write-side functions reuse the `conn` passed in by the caller; read-side functions establish and close their own connections.

5. **util_render.py**
   - **Purpose**: Graph structure rendering utility, rendering nodes / edges / source nodes into framed, tree-shaped text.
   - **Key function**: `render_structure_list(nodes, edges, source_nodes)`.

## Module Relationships

### Internal Relationships
- `LifecycleObserver` / `LogObserver` inherit from `observer.Observer`, each internally creating and binding an inlet and a spout, and putting records into the spout queue.
- `LifecycleInlet` / `LogInlet` inherit only from `funnel.BaseInlet` and provide only `send(record)`; they no longer consume events directly.
- `LifecycleSpout` / `LogSpout` inherit from `funnel.BaseSpout`, consuming the queue and persisting to disk.

### External Relationships
- **With the Observer module**: `LifecycleObserver` / `LogObserver` are `Observer` subclasses, registered into `ObserverHub` by `run_local_resources` / `run_reporting_resources` (`assembly/core_run.py`), and started/stopped uniformly along with the hub's `start` / `stop`.
- **With the Node module**: `BaseTaskNode.get_success_pairs()` / `get_error_pairs()` obtain `db_path` via `observers.find(LifecycleObserver)` before reading records, so they work both when running independently and under graph scheduling.
- **With the Runtime module**: `LogObserver` references `runtime.util_constant.LEVEL_DICT` for level filtering and `runtime.util_types.MetricsView` to read node summaries.
- **With the Funnel module**: Reuses the `BaseInlet` / `BaseSpout` base classes to implement thread-safe queues and consuming threads.

## Architecture Features

### Producer-Consumer Pattern

```mermaid
flowchart LR
    subgraph EventBus[Observer Layer]
        Hub[ObserverHub] --> LifecycleObs[LifecycleObserver]
        Hub --> LogObs[LogObserver]
    end

    subgraph Producer[Record Inlets]
        LifecycleObs -->|send record| LifecycleInlet[LifecycleInlet]
        LogObs -->|send record| LogInlet[LogInlet]
    end

    LifecycleInlet -->|queue.Queue| LifecycleQueue[Lifecycle Queue]
    LogInlet -->|queue.Queue| LogQueue[Log Queue]

    LifecycleQueue -->|background thread polling| LifecycleSpout[LifecycleSpout]
    LogQueue -->|background thread polling| LogSpout[LogSpout]

    LifecycleSpout -->|_handle_record| SQLiteFile[lifecycles/**/*.sqlite3]
    LogSpout -->|_handle_record| LogFile[logs/*.log]
```

### File Naming Convention

| Persistence Type | File Path Pattern |
|-----------|-------------|
| Log | `logs/flow_log({date}).log` |
| Lifecycle | `./lifecycles/{date}/flow_lifecycle({time}).sqlite3` |

### Batch Refresh Strategy

- Log files are written with **line buffering** (`buffering=1`), so readers can see newly appended logs in a timely manner.
- Lifecycle SQLite writes use **immediate commit**: `LifecycleSpout._handle_record()` calls `commit()` immediately after a record actually changes, with `_after_stop()` performing one more `commit()` as a safety net.
- Global spouts do not start/stop with individual executors; instead they are started and stopped uniformly by `run_local_resources` / `run_reporting_resources` over the entire runtime via `hub.start()` / `hub.stop()`, avoiding frequent file handle opens/closes.

## Usage Example

### Assembling onto an Observer Hub (Recommended)

```python
from celestialflow.observer import MetricsObserver, ObserverHub
from celestialflow.persist import LifecycleObserver, LogObserver

metrics_view = MetricsObserver()
hub = ObserverHub()
hub.add_observer(metrics_view)

lifecycle = LifecycleObserver()
log = LogObserver(metrics_view, log_level="INFO")
hub.add_observer(lifecycle)
hub.add_observer(log)

hub.start()
try:
    # ... run the task graph or a single node ...
    print(lifecycle.db_path, log.log_path)
finally:
    hub.stop()
```

### Using Only the Record Inlets

```python
from celestialflow.persist import InsertRecord, LifecycleInlet, LifecycleSpout

spout = LifecycleSpout()
spout.start()
inlet = LifecycleInlet().bind_spout(spout)

inlet.send(InsertRecord(input_event_id=1, ts=0.0, node="StageA", task="hello"))

spout.stop()
```

## Notes

1. **Event consumption happens at the observer layer**: `LifecycleInlet` / `LogInlet` no longer consume events; they only provide `send(record)`. Translating events into records is the responsibility of `LifecycleObserver` / `LogObserver`.
2. **State snapshots are separate from the event ledger**: the `status` table stores each task's latest state by `input_event_id`, and `current_event_id` points to the latest event corresponding to the current state; `events` / `event_parents` store the immutable events and their lineage. Both `status`'s `input_event_id` and `current_event_id` have unique indexes.
3. **Constructor parameters**: `LogObserver` requires `metrics_view` (`MetricsView`) and an optional `log_level` (default `runtime.util_log_level.DEFAULT_LOG_LEVEL`) at construction time.
4. **Path exposure**: `LifecycleObserver.db_path` / `LogObserver.log_path` are `None` before the spout starts.
5. **`__all__` only contains core symbols**: utility functions are located in `util_*` files and must be imported from `celestialflow.persist.util_xxx` as needed; termination-signal records such as `InsertTerminationInputRecord` / `InsertTerminationMergeRecord` exist only as members of the `LifecycleRecord` union and are not exported at package level.
