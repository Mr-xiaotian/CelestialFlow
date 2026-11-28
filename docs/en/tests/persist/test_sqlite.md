# tests/persist/test_sqlite.py

> 📅 Last Updated: 2026/11/26

## Purpose

Validates the sqlite utility functions in `celestialflow.persist.util_sqlite`, ensuring that table and index creation, status / event normalization, single-record insertion, event parent-edge writing, state transitions (failed / success / skipped / retry), deletion by `input_event_id`, and reads by node or event ID all behave correctly and reliably.

## Core Test Objects

All the functions under test come from `celestialflow.persist.util_sqlite`:

| Function | Description |
|------|------|
| `connect_db` | Establishes a connection (`check_same_thread=False`, WAL, `synchronous=NORMAL`, `foreign_keys=ON`) and creates the `status` / `events` / `event_parents` tables and indexes |
| `normalize_record` | Status record normalization; metadata rows without `input_event_id` return `None`; a missing `node` / `status` raises `KeyError`; `current_event_id` defaults to `input_event_id` |
| `row_to_record_dict` | Converts a status row into an outward-facing dictionary, deserializing `task_json` / `result_json` |
| `normalize_event_record` | Event record normalization; returns `None` when there is no `event_id`; a missing `event_type` / `node` raises `KeyError` |
| `row_to_event_dict` | Converts an event row into an outward-facing dictionary |
| `insert_record` | Inserts a single status row; metadata rows return `False` |
| `insert_event` | Inserts a single lifecycle event; metadata rows return `False` |
| `insert_event_parents` | Writes parent edges for an event; skips parent events that do not exist, and returns the number actually inserted |
| `promote_record_to_failed_by_input_event_id` | Changes the status to failed by `input_event_id`, advances `current_event_id`, and writes the error info |
| `promote_record_to_success_by_input_event_id` | Changes the status to success by `input_event_id`, advances `current_event_id`, and writes the result |
| `update_retry_by_input_event_id` | Updates a pending row's retry count / latest error / current event pointer by `input_event_id`, leaving the status unchanged; returns `False` when the record does not exist |
| `delete_record_by_input_event_id` | Deletes a status row by `input_event_id` |
| `load_event_record` | Reads an event by event ID; returns `None` when it does not exist |
| `load_event_parent_ids` | Reads the list of parent event IDs (ascending) by event ID; returns `[]` when it does not exist |
| `load_task_error_records` | Reads a list of `(task_json, (error_type, error_message))` per node |
| `load_task_result_records` | Reads a list of `(task_json, result_json)` per node |

This file also defines two test helper functions (not objects under test):

| Helper | Description |
|----------|------|
| `_insert_records(sqlite_path, records)` | Writes records one by one with `connect_db` + `insert_record`, skipping `sqlite3.IntegrityError` (duplicate `input_event_id`) and returning the actual number written |
| `_fetch_records(sqlite_path, status)` | Queries by `status` with `connect_db` and converts rows into a list of dictionaries via `row_to_record_dict`, for assertion reads |

## Table Structure and Indexes

| Table | Columns |
|----|------|
| `status` | `id`, `input_event_id`, `current_event_id`, `ts`, `node`, `status`, `error_type`, `error_message`, `task_json`, `result_json`, `retry_times` |
| `events` | `event_id`, `event_type`, `node`, `ts` |
| `event_parents` | `event_id`, `parent_id` |

Indexes:

| Index | Purpose |
|------|------|
| `idx_status_input_event_id` | Unique index on `status.input_event_id` |
| `idx_status_current_event_id` | Unique index on `status.current_event_id` |
| `idx_status_status_id` | Filter by status and sort by `id` |
| `idx_events_type_ts` | Query by event type + time |
| `idx_events_node_ts` | Query by node + time |
| `idx_event_parents_parent_id` | Reverse lookup of the child events of an event |

## Test Coverage Matrix

| Test Class | Case Count | Coverage Target |
|--------|--------|---------|
| `TestSpliteUtils` | 17 | Table and index creation, status / event normalization, insert and read, event parent edges (including missing parent events), failed / success / retry state transitions, deletion, per-node paired reads |

> The test class name `TestSpliteUtils` is a historical spelling (it should be `TestSqliteUtils`), kept as in the source code.

## Key Test Scenarios

### `test_connect_db_creates_table_and_indices`

- `connect_db` automatically creates the three tables `status` / `events` / `event_parents`.
- Asserts that all 6 indexes exist, and confirms via `PRAGMA index_list(status)` that `idx_status_input_event_id` is a unique index.
- Checks that the `status` column order is `id / input_event_id / current_event_id / ts / node / status / error_type / error_message / task_json / result_json / retry_times`, and the `events` column order is `event_id / event_type / node / ts`.

### Normalization

- `normalize_record`: metadata rows (only `timestamp` / `graph_name`) return `None`; valid records are completed with `input_event_id` / `current_event_id` (defaulting to the input event ID) and `retry_times=0`, and `task_json` is serialized into a JSON string.
- `normalize_record` raises `KeyError` when `node` or `status` is missing, with the message containing the corresponding field name.
- `normalize_record` returns `None` when only the legacy field `event_id` is present without `input_event_id`, so legacy-field compatibility reads are no longer performed.
- `normalize_event_record`: returns `None` when there is no `event_id`; valid records are normalized as-is; a missing `event_type` / `node` raises `KeyError`.

### Insert and Read

- `insert_record` returns `False` for metadata rows and `True` for valid records; when read back via `_fetch_records`, `task_json` is already deserialized, `result_json` is `None`, and `id` auto-increments in insertion order.
- `insert_event` returns `False` for metadata rows and `True` for valid events; `insert_event_parents(conn, 2, [1]) == 1`.
- Event 2 read back via `row_to_event_dict` / `load_event_record` has identical fields, and `load_event_parent_ids(db_path, 2) == [1]`.
- Reading non-existent events: `load_event_record(..., 999) is None`, and `load_event_parent_ids(..., 999) == []`.
- When the parent events are missing (only event 2 exists, with parent edges `[1, 3]`), `insert_event_parents` returns `0`, raises no foreign-key error, and writes no edges.

### State Transitions

- `promote_record_to_failed_by_input_event_id`: advances from the waiting status (`input_event_id=9`) to `current_event_id=19`, writes `status="failed"`, `ts=9.5`, `error_type="RuntimeError"`, `error_message="boom"`, and returns `True`.
- `promote_record_to_success_by_input_event_id`: advances from pending (`input_event_id=8`) to `current_event_id=18`, writes `status="success"`, `ts=8.5`, and `result_json`, with `task_json` unchanged.
- `update_retry_by_input_event_id`: writes `retry_times=2`, `ts`, `error_type` / `error_message`, and `current_event_id=17` to a pending row (`input_event_id=7`); the status remains `pending` and it returns `True`.
- Updating a non-existent `input_event_id=999` returns `False`.

### Deletion

- `delete_record_by_input_event_id(conn, 2)` returns `True`, and the remaining records' `input_event_id`s are `[1, 3]`.

### Paired Reads

- `load_task_error_records(db_path, "s1")` returns only s1's failed records, sorted by `id` ascending, with elements of the form `(task_json, (error_type, error_message))`.
- `load_task_result_records(db_path, "s8")` returns `[({"value": 8}, {"ok": True, "value": [1, 2, 3]})]`.

## How to Run

```bash
# Run all
pytest tests/persist/test_sqlite.py -v

# Match by keyword
pytest tests/persist/test_sqlite.py -k "connect or normalize" -v
pytest tests/persist/test_sqlite.py -k "insert" -v
pytest tests/persist/test_sqlite.py -k "promote or retry" -v
pytest tests/persist/test_sqlite.py -k "delete" -v
pytest tests/persist/test_sqlite.py -k "load_task" -v
```

## Notes

- Tests use the `tmp_path` fixture to create temporary sqlite files, automatically cleaned up after testing.
- The `sample_errors` fixture provides 3 valid failure records + 1 metadata row; valid records use the `input_event_id` field, and another case verifies that records carrying only the legacy field `event_id` are no longer accepted. The `sqlite_path` fixture provides the `tmp_path / "status.sqlite3"` path.
- All write operations are performed on the connection returned by `connect_db`, with the test itself calling `commit()` and `close()`.
- Both `status.input_event_id` and `status.current_event_id` have unique indexes; therefore `_insert_records` catches the `IntegrityError` caused by a duplicate `input_event_id` and skips it.
- The node identifier field is uniformly `node`, and all functions that read / filter per node use `node`.
- The related implementation is in `src/celestialflow/persist/util_sqlite.py`.
