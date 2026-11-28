# src/celestialflow/persist/util_sqlite.py

> 📅 Last Updated: 2026/11/26

`persist/util_sqlite.py` provides SQLite database connection management, state snapshot read/write, and event ledger read/write utilities, serving as the underlying storage engine for `LifecycleSpout`.

Functions are divided into two categories by **ownership of the connection lifecycle**:

- **Write operations that reuse the caller's connection**: they explicitly receive a `sqlite3.Connection`, and the caller (`LifecycleSpout`) is responsible for opening / `commit()` / closing it;
- **Read operations that own their connection**: they call `connect_db()` internally and `close()` in a `finally` block.

The serialization utilities (`normalize_record` / `row_to_record_dict` / `normalize_event_record` / `row_to_event_dict`) do not touch connections.

## Core Function Overview

| Function | Signature Highlights | Description |
|------|---------|------|
| `connect_db` | `(db_path) -> Connection` | Create a connection, configure PRAGMAs, and ensure the three tables and indexes exist |
| `normalize_record` | `(record) -> dict \| None` | Normalize a state record into a sqlite-writable parameter dictionary; returns `None` when `input_event_id` is missing |
| `row_to_record_dict` | `(row) -> dict` | Restore a `sqlite3.Row` into an outward-facing state dictionary |
| `normalize_event_record` | `(record) -> dict \| None` | Normalize an event record; returns `None` when `event_id` is missing |
| `row_to_event_dict` | `(row) -> dict` | Restore a `sqlite3.Row` into an outward-facing event dictionary |
| `insert_record` | `(conn, record) -> bool` | Insert a state snapshot (such as `pending`) |
| `insert_event` | `(conn, event) -> bool` | Insert an event ledger record |
| `insert_event_parents` | `(conn, event_id, parent_ids) -> int` | Write parent edges for an event; returns the number actually inserted |
| `promote_record_to_success_by_input_event_id` | `(conn, input_event_id, current_event_id, result, *, ts) -> bool` | Promote to `success` and write the result |
| `promote_record_to_failed_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts, error_type="", error_message="") -> bool` | Promote to `failed` and advance the current event pointer |
| `promote_record_to_skipped_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts) -> bool` | Promote to `skipped` and advance the current event pointer |
| `update_retry_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts, retry_times, error_type="", error_message="") -> bool` | Keep pending, updating the retry count, the latest error, and the current event pointer |
| `delete_record_by_input_event_id` | `(conn, input_event_id) -> bool` | Delete the state by `input_event_id` |
| `load_event_record` | `(db_path, event_id) -> dict \| None` | Read a single event record |
| `load_event_parent_ids` | `(db_path, event_id) -> list[int]` | Read all parent event IDs of an event (ascending) |
| `load_tasks_grouped_by_node` | `(db_path, statuses=("failed", "pending")) -> dict[str, list[dict]]` | Read records of the given statuses grouped by node |
| `load_task_error_records` | `(db_path, node) -> list[tuple[task, (error_type, error_message)]]` | Read the failed tasks and errors of a node as pairs |
| `load_task_result_records` | `(db_path, node) -> list[tuple[task, result]]` | Read the successful tasks and results of a node as pairs |

> The private helper `_ensure_table(conn)` is only called by `connect_db` and is not exposed.

```mermaid
flowchart LR
    subgraph Write["Write path (reuses conn)"]
        W1[insert_record]
        W2[insert_event]
        W3[insert_event_parents]
        W4[promote_record_to_*_by_input_event_id]
        W5[update_retry_by_input_event_id]
        W6[delete_record_by_input_event_id]
    end
    subgraph Read["Read path (owns conn)"]
        R1[load_event_record]
        R2[load_event_parent_ids]
        R3[load_tasks_grouped_by_node]
        R4[load_task_error_records]
        R5[load_task_result_records]
    end
    Spout[LifecycleSpout] -->|holds conn| Write
    W1 --> Status[(status table)]
    W4 --> Status
    W5 --> Status
    W6 --> Status
    W2 --> Events[(events table)]
    W3 --> Parents[(event_parents table)]
    Read -->|connect_db + close| Status
    Read -->|connect_db + close| Events
    Read -->|connect_db + close| Parents
```

## Database Table Structure

The database contains three tables: one **state snapshot table** and two **event ledger tables**.

### status (state snapshot)

```sql
CREATE TABLE IF NOT EXISTS status (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    input_event_id INTEGER NOT NULL,
    current_event_id INTEGER NOT NULL,
    ts REAL,
    node TEXT NOT NULL,
    status TEXT NOT NULL,
    error_type TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    task_json TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT 'null',
    retry_times INTEGER NOT NULL DEFAULT 0
)
```

- `input_event_id`: the stable identity of the task, equal to `TaskInputEvent.input_id`; all promote / retry updates locate by it;
- `current_event_id`: the latest event ID corresponding to the current state, advancing with success / failed / skipped / retry;
- `status`: `pending` / `success` / `failed` / `skipped`;
- `task_json` / `result_json`: JSON string columns; `error_type` / `error_message` / `retry_times` store error and retry information.

### events (immutable event ledger)

```sql
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY,
    event_type TEXT NOT NULL,
    node TEXT NOT NULL,
    ts REAL NOT NULL
)
```

`event_type` takes constants from `runtime.util_types.CTreeEvent`: `task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge`.

### event_parents (event lineage)

```sql
CREATE TABLE IF NOT EXISTS event_parents (
    event_id INTEGER NOT NULL,
    parent_id INTEGER NOT NULL,
    PRIMARY KEY (event_id, parent_id),
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (parent_id) REFERENCES events(event_id) ON DELETE CASCADE
)
```

**Indexes:**

- `idx_status_input_event_id` (UNIQUE): fast lookup by `input_event_id`, guaranteeing one state per input event
- `idx_status_current_event_id` (UNIQUE): fast lookup by `current_event_id`, guaranteeing at most one state per event
- `idx_status_status_id`: composite queries by `(status, id)`
- `idx_events_type_ts`: query events by `(event_type, ts)`
- `idx_events_node_ts`: query events by `(node, ts)`
- `idx_event_parents_parent_id`: reverse lookup of child events by `parent_id`

> No migration from old databases is provided: a database that only has the old `records` table or lacks the new columns will not be upgraded automatically; delete the old database and recreate it.

> The `node` field in the table identifies the node to which a task belongs (a business field that must be explicitly written by the caller).

## Connection Management

### connect_db

```python
def connect_db(db_path: str | Path) -> sqlite3.Connection:
```

- First calls `mkdir(parents=True, exist_ok=True)` to create the parent directory;
- Automatically configures PRAGMAs:
  - `journal_mode=WAL` — writes do not block reads
  - `synchronous=NORMAL` — balances performance and safety
  - `foreign_keys=ON` — enables foreign key constraints (`event_parents` cascade deletion depends on it)
- `check_same_thread=False` — allows cross-thread use (the consuming spout has only a single consumer thread);
- `row_factory = sqlite3.Row`, so query results can be accessed by column name;
- Finally calls `_ensure_table(conn)` to create tables, add missing columns, create indexes, and `commit()`.

> This function **only creates** the connection; closing and committing are the caller's responsibility.

## Record Serialization

### normalize_record

```python
def normalize_record(record: dict[str, Any]) -> dict[str, Any] | None:
```

- `input_event_id` is taken directly from `record["input_event_id"]`; when missing, returns `None` (non-business records are ignored, and the old field `event_id` is no longer accepted).
- When `current_event_id` is missing, it defaults to the same value as `input_event_id`.
- Business records must explicitly provide `node`, `status`, and `task_json`.
- The output is a standard parameter dictionary: `input_event_id` / `current_event_id` / `node` / `status` / `error_type` / `error_message` / `ts` / `task_json` / `result_json` / `retry_times`, where `task_json` / `result_json` are the result of `json.dumps(..., ensure_ascii=False)`.
- Defaults: `error_type` / `error_message` are empty strings, `ts` is `0.0`, and `retry_times` is `0`.

### row_to_record_dict

```python
def row_to_record_dict(row: sqlite3.Row) -> dict[str, Any]:
```

Converts a sqlite state row into an outward-facing record dictionary (`id` / `input_event_id` / `current_event_id` / `ts` / `node` / `status` / `error_type` / `error_message` / `task_json` / `result_json` / `retry_times`), where `task_json` / `result_json` are restored via `json.loads`.

### normalize_event_record

```python
def normalize_event_record(record: dict[str, Any]) -> dict[str, Any] | None:
```

- Returns `None` when `event_id` is missing (non-business records are ignored).
- Business events must explicitly provide `event_type` and `node`.
- The output is `event_id` / `event_type` / `node` / `ts` (`ts` defaults to `0.0`).

### row_to_event_dict

```python
def row_to_event_dict(row: sqlite3.Row) -> dict[str, Any]:
```

Converts a sqlite event row into an outward-facing dictionary (`event_id` / `event_type` / `node` / `ts`).

## Write Operations (reusing the caller's connection)

The following functions receive `conn`, **do not commit or close**, and the caller must `commit()` itself after the change. Except for `insert_event_parents`, which returns the number of inserted rows, the return values are all `bool`, indicating whether a record was actually affected (`cursor.rowcount > 0`; `insert_*` returns `True` after a successful INSERT, and `False` when a non-business record is ignored).

| Function | Behavior |
|------|------|
| `insert_record(conn, record)` | INSERT into `status` after normalization; relies on the `input_event_id` unique index, so a duplicate write raises `sqlite3.IntegrityError` |
| `insert_event(conn, event)` | INSERT into `events` after normalization; `event_id` is the primary key, so a duplicate write raises `sqlite3.IntegrityError` |
| `insert_event_parents(conn, event_id, parent_ids)` | Writes `(event_id, parent_id)` for `event_id` one by one; writes only when **the parent event already exists in `events`**, skipping missing parent events; returns the number actually inserted |
| `promote_record_to_success_by_input_event_id(conn, input_event_id, current_event_id, result, *, ts)` | `status='success'`, writes `ts` and `result_json`, advances `current_event_id` to the success event, and clears `error_type` / `error_message` |
| `promote_record_to_failed_by_input_event_id(conn, input_event_id, current_event_id, *, ts, error_type="", error_message="")` | `status='failed'`, writes `ts` and the error information, and advances `current_event_id` to the error event |
| `promote_record_to_skipped_by_input_event_id(conn, input_event_id, current_event_id, *, ts)` | `status='skipped'`, writes `ts`, advances `current_event_id`, and clears the error fields |
| `update_retry_by_input_event_id(conn, input_event_id, current_event_id, *, ts, retry_times, error_type="", error_message="")` | Only updates `current_event_id` / `retry_times` / `ts` / the error information, and **does not change** `status` (stays pending) |
| `delete_record_by_input_event_id(conn, input_event_id)` | `DELETE FROM status WHERE input_event_id = ?` |

> All state updates are located by **`input_event_id`**; `current_event_id` is merely the current event pointer being written and does not change the task identity. Since both `input_event_id` and `current_event_id` have unique indexes, initializing the same task's state twice or pointing two states at the same event triggers `sqlite3.IntegrityError`.

## Read Operations (owning the connection)

The following functions call `connect_db(db_path)` internally and `close()` in a `finally` block, so the caller does not need to manage connections.

### load_event_record

```python
def load_event_record(db_path: str | Path, event_id: int) -> dict[str, Any] | None:
```

Reads the `events` table by `event_id`; returns `None` when it does not exist.

### load_event_parent_ids

```python
def load_event_parent_ids(db_path: str | Path, event_id: int) -> list[int]:
```

Reads all `parent_id` values from `event_parents` by `event_id`, returning them in ascending order.

### load_tasks_grouped_by_node

```python
def load_tasks_grouped_by_node(
    db_path: str | Path,
    statuses: Iterable[str] = ("failed", "pending"),
) -> dict[str, list[dict[str, Any]]]:
```

- When `statuses` is empty, returns `{}` directly;
- Reads with `ORDER BY node ASC, id ASC`;
- Returns `{node_name: [{"task_json": task, "error_type": str, "status": str}, ...]}`, where `task_json` has already been restored to a Python object via `json.loads`.

### load_task_error_records

```python
def load_task_error_records(
    db_path: str | Path, node: str
) -> list[tuple[Any, tuple[str, str]]]:
```

Reads the records with `status='failed'` in the specified node, returning `[(task, (error_type, error_message)), ...]` ordered by `id ASC`.

### load_task_result_records

```python
def load_task_result_records(db_path: str | Path, node: str) -> list[tuple[Any, Any]]:
```

Reads the records with `status='success'` in the specified node, returning `[(task, result), ...]` ordered by `id ASC`.

## Usage Examples

### Basic Write and Read

```python
from celestialflow.persist.util_sqlite import (
    connect_db,
    insert_event,
    insert_event_parents,
    insert_record,
    load_task_result_records,
    promote_record_to_success_by_input_event_id,
)

# 1. Create a connection (auto-configuration + table creation)
conn = connect_db("test_data.sqlite3")

# 2. Write the input event and the pending state
insert_event(
    conn,
    {"event_id": 1, "event_type": "task.input", "node": "StageA", "ts": 0.0},
)
insert_record(
    conn,
    {
        "input_event_id": 1,
        "current_event_id": 1,
        "ts": 0.0,
        "node": "StageA",
        "status": "pending",
        "task_json": {"x": 1},
    },
)

# 3. Write the success event (parent edge points to the input event) and promote the state to success
insert_event(
    conn,
    {"event_id": 2, "event_type": "task.success", "node": "StageA", "ts": 0.1},
)
insert_event_parents(conn, 2, [1])
promote_record_to_success_by_input_event_id(conn, 1, 2, {"y": 2}, ts=0.1)
conn.commit()
conn.close()

# 4. On reads, the functions manage the connection themselves
for task, result in load_task_result_records("test_data.sqlite3", node="StageA"):
    print(task, "->", result)
```

### Tracing Event Lineage

```python
from celestialflow.persist.util_sqlite import load_event_parent_ids, load_event_record

db_path = "lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3"
event = load_event_record(db_path, 2)
parents = load_event_parent_ids(db_path, 2)
print(event)  # {'event_id': 2, 'event_type': 'task.success', 'node': 'StageA', 'ts': ...}
print(parents)  # [1]
```

### Loading Grouped by Node

```python
from celestialflow.persist.util_sqlite import load_tasks_grouped_by_node

grouped = load_tasks_grouped_by_node(
    "lifecycles/2026-10-30/flow_lifecycle(10-00-00-123).sqlite3",
    ("failed", "pending"),
)
for node_name, items in grouped.items():
    print(node_name, len(items))
```

### Reading Task Error / Result Pairs

```python
from celestialflow.persist.util_sqlite import (
    load_task_error_records,
    load_task_result_records,
)

db_path = "lifecycles/2026-10-30/flow_lifecycle(10-00-00-123).sqlite3"
errors = load_task_error_records(
    db_path, node="StageA"
)  # [(task, (error_type, error_message))]
results = load_task_result_records(db_path, node="StageA")  # [(task, result)]
```

## Notes

1. **Connection ownership**: write operations (`insert_*` / `promote_*` / `update_retry` / `delete`) require the caller to pass in `conn` and to `commit()` manually; all `load_*` read functions establish and close connections internally.
2. **Stable state identity**: `status` identifies a task by `input_event_id`; promote / retry only updates `current_event_id` and never rewrites `input_event_id`.
3. **Uniqueness**: both `input_event_id` and `current_event_id` have unique indexes; `insert_record` / `insert_event` use a plain `INSERT`, so a duplicate write raises `sqlite3.IntegrityError`, which the caller must handle.
4. **Event lineage**: `insert_event_parents` only connects already-existing parent events; parent events should be written before child events, otherwise that parent edge is silently skipped. `event_parents` has cascading foreign keys to `events`.
5. **Filtering rule**: `normalize_record` filters out records missing `input_event_id` (and without the old `event_id`), returning `None`, and `insert_record` then returns `False`; `normalize_event_record` behaves likewise for records missing `event_id`.
6. **JSON fields**: `task_json` and `result_json` are `json.dumps`-serialized strings in the database; `row_to_record_dict` and the various `load_*` functions restore them with `json.loads` when reading.
7. **`retry_times`**: maintained by `update_retry_by_input_event_id`, recording the number of retries before a task is promoted.
8. **Business fields are explicitly written**: `node` and `status` are business fields that must be explicitly provided by the caller (such as the records constructed by `LifecycleObserver`) when writing a state; `normalize_record` does not make default inferences.
