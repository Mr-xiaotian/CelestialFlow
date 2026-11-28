# src/celestialflow/persist/core_lifecycle.py

> 📅 Last Updated: 2026/11/26

`persist/core_lifecycle.py` is responsible for task Lifecycle persistence: it records the state transitions of a task throughout its lifecycle (pending → success / failed / skipped, as well as retry count updates), and also writes each lifecycle event itself and its parent-edge lineage into the event ledger, finally persisting into SQLite database files under the `lifecycles/` directory.

The core components are the record types `InsertRecord` / `PromoteSuccessRecord` / `PromoteFailedRecord` / `UpdateRetryRecord` / `PromoteSkippedRecord` / `InsertTerminationInputRecord` / `InsertTerminationMergeRecord`, the listener `LifecycleSpout`, the inlet `LifecycleInlet`, and the observer facade `LifecycleObserver`.

The database holds two kinds of data:

- **State snapshots** (the `status` table): identifies a task by `input_event_id`, storing its current `status`, result / error information, and retry count, with `current_event_id` pointing to the latest event corresponding to that state;
- **Event ledger** (the `events` + `event_parents` tables): immutably records all lifecycle events and the parent-child relationships (lineage) between events.

## Architecture Design

### Data Flow

```mermaid
flowchart LR
    subgraph EventLayer["Observer Layer"]
        Hub[ObserverHub] -->|on_event| Obs[LifecycleObserver]
        Obs -->|build LifecycleRecord| Inlet[LifecycleInlet]
    end
    Inlet -->|send record| Queue[queue.Queue]
    Queue -->|background thread polling| Spout[LifecycleSpout._handle_record]
    Spout -->|event ledger| Events[(events / event_parents)]
    Spout -->|state snapshot| Status[(status)]
    Events --- DB[lifecycles/**/*.sqlite3]
    Status --- DB
```

The system uses a **Producer-Consumer** pattern:

1. **LifecycleObserver (observer + translator)**: inherits `Observer`, translates observed events into the corresponding record dataclasses in `on_event()` and puts them into a thread-safe queue via `LifecycleInlet.send()`; it is also responsible for the spout's `start()` / `stop()` and exposes `db_path`.
2. **LifecycleInlet (record inlet)**: inherits only `BaseInlet`, provides a typed `send(record)`, and does not consume events directly or operate on the database.
3. **LifecycleSpout (consumer)**: inherits `BaseSpout`, runs in an independent background thread, and writes the event ledger and advances the `status` state snapshot according to the concrete record type.

## Record Types

All records are read-only `dataclass`es with `frozen=True, slots=True`, and can be dispatched by type using `match`. The `node` in a record is used to fill the node column of the event ledger and status rows.

### InsertRecord

The pending state written when a new task enters a node, which also adds a `task.input` event to the event ledger.

| Field | Type | Description |
|------|------|------|
| `input_event_id` | `int` | Task input event ID (`TaskInputEvent.input_id`) |
| `ts` | `float` | Record timestamp |
| `node` | `str` | Node name |
| `task` | `Any` | The JSON-friendly payload of the task (already processed by `to_persisted_payload`) |
| `parent_ids` | `tuple[int, ...]` | Parent event IDs, default `()`; when delivered upstream, the result event ID that produced the task |

### PromoteSuccessRecord

Promotes the pending state to success, writes the task result, and also adds a `task.success` event to the event ledger.

| Field | Type | Description |
|------|------|------|
| `input_event_id` | `int` | Task input event ID (`TaskSuccessEvent.task_id`) |
| `success_id` | `int` | Success event ID (`TaskSuccessEvent.success_id`) |
| `ts` | `float` | Record timestamp |
| `node` | `str` | Node name |
| `result` | `Any` | The JSON-friendly payload of the task result |

### PromoteFailedRecord

Promotes the pending state to failed and adds a `task.error` event.

| Field | Type | Description |
|------|------|------|
| `input_event_id` | `int` | Task input event ID (`TaskFailEvent.task_id`) |
| `error_id` | `int` | Final failure event ID (`TaskFailEvent.error_id`) |
| `ts` | `float` | Record timestamp |
| `node` | `str` | Node name |
| `error_type` | `str` | Exception type name (`type(exception).__name__`) |
| `error_message` | `str` | Exception message (`str(exception)`) |

### UpdateRetryRecord

Updates the pending state's retry count and latest failure information, and adds a `task.retry` event.

| Field | Type | Description |
|------|------|------|
| `input_event_id` | `int` | Task input event ID (`TaskRetryEvent.task_id`) |
| `retry_id` | `int` | Retry event ID (`TaskRetryEvent.retry_id`) |
| `ts` | `float` | Record timestamp |
| `node` | `str` | Node name |
| `retry_times` | `int` | Number of retries so far (`TaskRetryEvent.retry_times`) |
| `error_type` | `str` | Latest exception type name |
| `error_message` | `str` | Latest exception message |

### PromoteSkippedRecord

Promotes the pending state to skipped and adds a `task.skip` event.

| Field | Type | Description |
|------|------|------|
| `input_event_id` | `int` | Task input event ID (`TaskSkipEvent.task_id`) |
| `skip_id` | `int` | Skip event ID (`TaskSkipEvent.skip_id`) |
| `ts` | `float` | Record timestamp |
| `node` | `str` | Node name |

### InsertTerminationInputRecord

Writes only a `termination.input` event and produces no state snapshot.

| Field | Type | Description |
|------|------|------|
| `termination_id` | `int` | Termination-signal event ID (`TerminationInputEvent.termination_id`) |
| `ts` | `float` | Record timestamp |
| `node` | `str` | Node name |

### InsertTerminationMergeRecord

Writes a `termination.merge` event and all of its parent edges.

| Field | Type | Description |
|------|------|------|
| `termination_id` | `int` | Merged termination-signal event ID (`TerminationMergeEvent.termination_id`) |
| `ts` | `float` | Record timestamp |
| `node` | `str` | Node name |
| `parent_ids` | `tuple[int, ...]` | Termination-signal event IDs participating in the merge |

### LifecycleRecord

```python
type LifecycleRecord = (
    InsertRecord
    | PromoteSuccessRecord
    | PromoteFailedRecord
    | UpdateRetryRecord
    | PromoteSkippedRecord
    | InsertTerminationInputRecord
    | InsertTerminationMergeRecord
)
```

Both `LifecycleInlet.send()` and `LifecycleSpout._handle_record()` accept this union type, and `match` decides the write semantics according to the concrete type.

## LifecycleSpout

`LifecycleSpout` inherits `BaseSpout` and is responsible for managing the creation and writing of the SQLite database file.

### Initialization and Startup

```python
class LifecycleSpout(BaseSpout):
    def __init__(self) -> None:
        """Initialize the lifecycle record listener."""
        super().__init__()

        self.db_path: Path | None = None
        self._conn: sqlite3.Connection | None = None
```

After startup (`_before_start()`), a `flow_lifecycle({time}).sqlite3` file is created under the `./lifecycles/{date}/` directory and a sqlite connection is established. The time part is taken from `%H-%M-%S-%f` and truncated to milliseconds, avoiding multiple runs within the same second overwriting each other.

```python
from celestialflow.persist import LifecycleSpout

lifecycle_spout = LifecycleSpout()
lifecycle_spout.start()
print(lifecycle_spout.db_path)  # ./lifecycles/2026-11-13/flow_lifecycle(....).sqlite3
lifecycle_spout.stop()
```

`_after_stop()` calls `commit()` first and then closes the connection, ensuring remaining transactions are flushed to disk.

### _handle_record Record Types

`LifecycleSpout._handle_record(record: LifecycleRecord)` first writes the event ledger for each record, then advances the state snapshot as needed:

| Record | Event Ledger | State Snapshot |
|------|---------|---------|
| `InsertRecord` | `insert_event` writes `task.input`; `insert_event_parents` writes the `parent_ids` parent edges | `insert_record` writes `pending`, `current_event_id = input_event_id` |
| `PromoteSuccessRecord` | `insert_event` writes `task.success`; parent edges point to `input_event_id` | `promote_record_to_success_by_input_event_id`: `status='success'`, writes the result, `current_event_id = success_id`, clears the error fields |
| `PromoteFailedRecord` | `insert_event` writes `task.error`; parent edges point to `input_event_id` | `promote_record_to_failed_by_input_event_id`: `status='failed'`, writes the error information, `current_event_id = error_id` |
| `UpdateRetryRecord` | `insert_event` writes `task.retry`; parent edges point to `input_event_id` | `update_retry_by_input_event_id`: keeps `pending`, updates `retry_times` and the latest error, `current_event_id = retry_id` |
| `PromoteSkippedRecord` | `insert_event` writes `task.skip`; parent edges point to `input_event_id` | `promote_record_to_skipped_by_input_event_id`: `status='skipped'`, `current_event_id = skip_id`, clears the error fields |
| `InsertTerminationInputRecord` | `insert_event` writes `termination.input` | none |
| `InsertTerminationMergeRecord` | `insert_event` writes `termination.merge`; `insert_event_parents` writes all `parent_ids` parent edges | none |

Write semantics:

- If the connection is not initialized (`_conn is None`), raise `InitializationError`;
- The event type strings come from `runtime.util_types.CTreeEvent` (`task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge`);
- `insert_event_parents` writes edges only for **existing** parent events; missing parent events are skipped. Therefore parent events must be written before child events (the processing order of a single task naturally satisfies this);
- Each underlying write function returns a `bool` indicating "whether the record was actually changed"; `changed` accumulates via logical OR, and `commit()` is called only when `changed` is `True`.

### Status Key and Event Pointer

The `status` table stores two event IDs at the same time:

- `input_event_id`: the stable identity of the task, equal to `TaskInputEvent.input_id`; all promote / retry updates use it as the `WHERE` condition, and it has a unique index;
- `current_event_id`: the latest event ID corresponding to the current state, advancing with success / failed / skipped / retry, and likewise has a unique index.

Therefore the same task state no longer rewrites `input_event_id` on update, and the full event evolution is preserved in `events` / `event_parents`, traceable via `load_event_record` / `load_event_parent_ids`.

### File Path

Lifecycle data is saved under `./lifecycles/` by default, archived by date:

```text
./lifecycles/
└── 2026-11-13/
    └── flow_lifecycle(14-30-05-123).sqlite3
```

## LifecycleInlet

```python
class LifecycleInlet(BaseInlet):
    def send(self, record: LifecycleRecord) -> None: ...
```

- It inherits only `BaseInlet` and is **no longer an `Observer`**, so it does not consume events;
- `send()` delegates to `BaseInlet.send()`, putting the record into the queue of the bound spout;
- Calling `send()` without a bound spout causes `BaseInlet` to raise `InitializationError`;
- `bind_spout(spout)` comes from `BaseInlet` and returns `self` to support chained calls.

```python
lifecycle_inlet = LifecycleInlet().bind_spout(lifecycle_spout)
```

## LifecycleObserver

```python
class LifecycleObserver(Observer):
    def __init__(self) -> None: ...

    @property
    def db_path(self) -> Path | None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_event(self, event: Event) -> None: ...
```

- `__init__` internally creates a `LifecycleSpout` and constructs `LifecycleInlet().bind_spout(spout)`;
- `db_path` passes through the spout's database path; it is `None` before the spout starts;
- `start()` / `stop()` start / stop the spout's background write loop respectively;
- `on_event()` generates records according to the event type; events it does not care about fall into `case _: pass` and are ignored.

### Mapping from Events to Records

| Event | Generated Record | Field Sources |
|------|-----------|---------|
| `TaskInputEvent` | `InsertRecord` | `input_event_id=event.input_id`, `node=event.node`, `task=to_persisted_payload(event.task)`, `parent_ids=event.parent_ids` |
| `TaskSuccessEvent` | `PromoteSuccessRecord` | `input_event_id=event.task_id`, `success_id=event.success_id`, `node=event.node`, `result=to_persisted_payload(event.result)` |
| `TaskFailEvent` | `PromoteFailedRecord` | `input_event_id=event.task_id`, `error_id=event.error_id`, `node=event.node`, `error_type=type(event.exception).__name__`, `error_message=str(event.exception)` |
| `TaskSkipEvent` | `PromoteSkippedRecord` | `input_event_id=event.task_id`, `skip_id=event.skip_id`, `node=event.node` |
| `TaskRetryEvent` | `UpdateRetryRecord` | `input_event_id=event.task_id`, `retry_id=event.retry_id`, `node=event.node`, `retry_times=event.retry_times`, latest error type / message |
| `TerminationInputEvent` | `InsertTerminationInputRecord` | `termination_id=event.termination_id`, `node=event.node` |
| `TerminationMergeEvent` | `InsertTerminationMergeRecord` | `termination_id=event.termination_id`, `node=event.node`, `parent_ids=tuple(event.parent_ids)` |

Notes:

- The `ts` of every record is `datetime.now().timestamp()` at record construction time;
- Task events (`TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskSkipEvent` / `TaskRetryEvent`) write both the event ledger and maintain the state snapshot; termination-signal events only write the event ledger and produce no state row; node / graph events are ignored;
- Retry records keep the `pending` state and are ultimately promoted by success / failure / skip records;
- `LifecycleObserver` only writes to the queue and does not operate on the database directly; all I/O is performed in the background thread of `LifecycleSpout`.

## Usage Example

### Through the Observer Facade (Recommended)

```python
from celestialflow.observer import TaskInputEvent, TaskSuccessEvent
from celestialflow.persist import LifecycleObserver

observer = LifecycleObserver()
observer.start()
try:
    observer.on_event(
        TaskInputEvent(node="StageA", task="hello", task_repr="'hello'", input_id=1)
    )
    observer.on_event(
        TaskSuccessEvent(
            node="StageA",
            task="hello",
            task_repr="'hello'",
            result="HELLO",
            result_repr="'HELLO'",
            elapsed=0.01,
            task_id=1,
            success_id=2,
        )
    )
finally:
    observer.stop()

print(observer.db_path)  # ./lifecycles/2026-11-13/flow_lifecycle(...).sqlite3
```

In actual usage, `LifecycleObserver` is registered into the hub by `run_local_resources` / `run_reporting_resources` in `assembly/core_run.py`, and started/stopped uniformly along with the hub's `start()` / `stop()`; the context itself yields `None`, so the database path must be obtained via `observers.find(LifecycleObserver).db_path`.

### Delivering Records Manually

```python
from celestialflow.persist import InsertRecord, LifecycleInlet, LifecycleSpout

spout = LifecycleSpout()
spout.start()
inlet = LifecycleInlet().bind_spout(spout)

inlet.send(InsertRecord(input_event_id=1, ts=0.0, node="StageA", task={"x": 1}))

spout.stop()
```

To read persisted records, use the read functions of `util_sqlite`: `load_tasks_grouped_by_node` (read records of the given statuses grouped by node), `load_task_error_records` (read the `(task, (error_type, error_message))` pairs of a node), and `load_task_result_records` (read the `(task, result)` pairs of a node). To trace event lineage, use `load_event_record` (read a single event) and `load_event_parent_ids` (read the parent event IDs of an event).

```python
from celestialflow.persist.util_sqlite import load_event_parent_ids, load_event_record

event = load_event_record("lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3", 2)
parents = load_event_parent_ids("lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3", 2)
print(event, parents)
```

## Notes

1. **SQLite storage**: uses WAL mode + `check_same_thread=False`, supporting cross-thread read/write (see `util_sqlite.connect_db`).
2. **State snapshot + event ledger**: `status` uses `input_event_id` as the stable identity and `current_event_id` to point to the latest event; `events` / `event_parents` immutably record events and lineage, and the two are written together in `_handle_record`.
3. **Commit on demand**: `commit()` only happens after the underlying write operation actually modifies a record; `_after_stop()` performs one more fallback commit.
4. **Inlet only writes the queue**: `LifecycleInlet` does not directly operate on the database, nor does it consume events; all I/O is performed in the background thread of `LifecycleSpout`.
5. **Observer and inlet are now split**: event consumption is uniformly done by `LifecycleObserver.on_event()`, and `LifecycleInlet` only keeps `send(record)`.
6. **Cross-package imports**: `Event` / `Observer` / the various `*Event` classes are imported uniformly through the package-level `from ..observer import (...)` statement, following the cross-package import rule for `core_*`.
