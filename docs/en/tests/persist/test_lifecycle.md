# tests/persist/test_lifecycle.py

> 📅 Last Updated: 2026/11/26

## Purpose

Verifies the lifecycle persistence capability of `LifecycleObserver` in `celestialflow.persist.core_lifecycle`: the observer translates task events and termination events into `LifecycleRecord`s, delivers them to the background `LifecycleSpout` via `LifecycleInlet.send()`, and the spout synchronously writes them into three sqlite tables — the status snapshot table `status`, the immutable event ledger `events`, and the event parent-edge table `event_parents`. The tests also cover error / result readback, retry counts, and skip and termination event lineage.

## Core Test Objects

| Class / Object | Source | Description |
|-----------|------|------|
| `LifecycleObserver` | `celestialflow.persist.core_lifecycle` | Observer facade: internally creates and binds `LifecycleSpout` and `LifecycleInlet`, provides `start()` / `stop()` / `db_path`, and translates events into lifecycle records in `on_event(event)` |
| `LifecycleRecord` | `celestialflow.persist.core_lifecycle` | Record union type whose members are the following 7 immutable dataclasses |
| `InsertRecord` | Same as above | `TaskInputEvent` → writes a `task.input` event + `pending` status; carries `parent_ids` for parent-edge insertion |
| `PromoteSuccessRecord` | Same as above | Writes a `task.success` event, promotes pending to `success`, and advances `current_event_id` to `success_id` |
| `PromoteFailedRecord` | Same as above | Writes a `task.error` event, promotes pending to `failed`, and advances `current_event_id` to `error_id` |
| `UpdateRetryRecord` | Same as above | Writes a `task.retry` event, updates the pending row's `retry_times` / latest error / `current_event_id`, and the status remains `pending` |
| `PromoteSkippedRecord` | Same as above | Writes a `task.skip` event, promotes pending to `skipped`, and advances `current_event_id` to `skip_id` |
| `InsertTerminationInputRecord` | Same as above | Only writes a `termination.input` event, without touching `status` |
| `InsertTerminationMergeRecord` | Same as above | Writes a `termination.merge` event plus multiple parent edges, without touching `status` |
| `LifecycleSpout` / `LifecycleInlet` | Same as above | Background sqlite writer and record entry point; assembled internally by `LifecycleObserver`, so tests do not instantiate them directly |
| `load_event_record` / `load_event_parent_ids` | `celestialflow.persist.util_sqlite` | Reads an event itself and its list of parent event IDs by event ID |
| `load_task_error_records` / `load_task_result_records` | Same as above | Reads task-error / task-result pairs per node |
| `connect_db` | Same as above | Establishes a connection and handles table structure initialization |
| Event types | `celestialflow.observer` | `TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskRetryEvent` / `TaskSkipEvent` / `TerminationInputEvent` / `TerminationMergeEvent` |

## sqlite Table Structure

| Table | Semantics | Key Columns |
|----|------|--------|
| `status` | Current status snapshot (one row per input event) | `input_event_id` (unique), `current_event_id` (unique), `ts`, `node`, `status`, `error_type`, `error_message`, `task_json`, `result_json`, `retry_times` |
| `events` | Immutable event ledger | `event_id` primary key, `event_type`, `node`, `ts` |
| `event_parents` | Event causal edges | `(event_id, parent_id)` composite primary key, with foreign-key cascade deletion |

`status` uses two event pointers to distinguish identity from progress: `input_event_id` identifies "which input", while `current_event_id` points to the event to which that input has currently evolved (the `success_id` after success, `error_id` after failure, `skip_id` when skipped, and `retry_id` for a retry).

## Record Mapping

| Event | Record Produced | Storage Semantics |
|------|-----------|---------|
| `TaskInputEvent` | `InsertRecord(input_event_id=input_id, ts, node, task, parent_ids)` | Writes a `task.input` event; `status` gains a `pending` row with both event pointers set to `input_id` |
| `TaskSuccessEvent` | `PromoteSuccessRecord(input_event_id=task_id, success_id, ts, node, result)` | Writes a `task.success` event (parent edge is `task_id`); `status="success"`, `current_event_id=success_id`, clears the error fields, and writes `result_json` |
| `TaskFailEvent` | `PromoteFailedRecord(input_event_id=task_id, error_id, ts, node, error_type, error_message)` | Writes a `task.error` event (parent edge is `task_id`); `status="failed"`, `current_event_id=error_id` |
| `TaskRetryEvent` | `UpdateRetryRecord(input_event_id=task_id, retry_id, ts, node, retry_times, error_type, error_message)` | Writes a `task.retry` event (parent edge is `task_id`); only updates `retry_times` / the latest error / `current_event_id`, and the status remains `pending` |
| `TaskSkipEvent` | `PromoteSkippedRecord(input_event_id=task_id, skip_id, ts, node)` | Writes a `task.skip` event (parent edge is `task_id`); `status="skipped"`, `current_event_id=skip_id`, clears the error fields |
| `TerminationInputEvent` | `InsertTerminationInputRecord(termination_id, ts, node)` | Only writes a `termination.input` event |
| `TerminationMergeEvent` | `InsertTerminationMergeRecord(termination_id, ts, node, parent_ids)` | Writes a `termination.merge` event and all its parent edges |

## Test Coverage Matrix

| Test Class | Case Count | Coverage Target |
|--------|--------|---------|
| `TestLifecyclePersistence` | 5 | Full lifecycle (failure / success) and event lineage, success result persistence, retry promotion, skip promotion, termination events |

## Key Test Scenarios

### `test_lifecycle_persistence`

Covers the two chains `input → failure` and `input → success` (nodes s1 / s2).

- s1: `TaskInputEvent("s1", "data1", ..., input_id=1)` writes a `task.input` event and a pending status; afterwards `TaskFailEvent(..., error_id=21)` promotes it to failed.
- s2: `TaskInputEvent("s2", ..., input_id=2)` + `TaskSuccessEvent(..., success_id=3)` promotes it to success.
- Asserts that `db_path` exists and has the `.sqlite3` suffix; `load_task_error_records(db_path, "s1") == [("data1", ("ValueError", "oops"))]`.
- Event ledger: event 1 is `task.input` / `s1` with no parent edges; event 21 is `task.error` / `s1` with parent edges `[1]`; event 3 is `task.success` / `s2` with parent edges `[2]`.
- The status table is asserted in ascending `id` order to have `(input_event_id, current_event_id)` equal to `[(1, 21), (2, 3)]`, with `node` / `status` / `error_type` / `error_message` / `task_json` / `result_json` checked field by field; the `ts` of both rows is greater than 0.

### `test_success_persistence`

- s1 and s2 each send an input + success event (results 100 / 200), with `success_id` values 2 / 4 respectively.
- Asserts that `load_task_result_records(db_path, "s1") == [("task1", 100)]`, proving that results are read back paired by node.

### `test_retry_persistence`

- s1: input 1 → two `TaskRetryEvent`s (`retry_id` 11, 12 with `retry_times` 1, 2) → success event 3.
- s2: input 2 → two retries (`retry_id` 13, 14) → failure event 22.
- Asserts that the parent edges of all status events point to their owning input event: the parent edges of 11/12/3 are `[1]`, and those of 13/14/22 are `[2]`.
- The status table `(input_event_id, current_event_id, retry_times)` is `[(1, 3, 2), (2, 22, 2)]`: after success `current_event_id` is the `success_id`, after failure it is the `error_id`, and the retry count is preserved on promotion.
- The success row has empty error fields and `result_json` equal to `"ok"`; the failure row keeps the final error `("ValueError", "final boom")` and `result_json` is `null`.

### `test_skip_persistence`

- s1: input 1 + `TaskSkipEvent(..., skip_id=31)`, the status is promoted to `skipped` with `current_event_id=31`.
- s2: input 2 + success event 3, as a control.
- Asserts that `(input_event_id, current_event_id, status)` is `[(1, 31, "skipped"), (2, 3, "success")]`; the skip row has empty error fields, `task_json` equal to `"skip_me"`, and `result_json` equal to `null`.

### `test_termination_events_persist_to_event_tables`

- Sends two `TerminationInputEvent`s (`termination_id` 41, 42) and one `TerminationMergeEvent(parent_ids=[41, 42], termination_id=50)`.
- Asserts that event 41 has type `termination.input` with empty parent edges; event 50 has type `termination.merge` with parent edges `[41, 42]`.
- This case shows that termination events only enter the event ledger and do not produce `status` rows.

## Data Flow

```mermaid
flowchart LR
    E[observation event] --> O[LifecycleObserver.on_event]
    O -->|InsertRecord| I[LifecycleInlet.send]
    O -->|PromoteSuccessRecord| I
    O -->|PromoteFailedRecord| I
    O -->|UpdateRetryRecord| I
    O -->|PromoteSkippedRecord| I
    O -->|InsertTermination*Record| I
    I -->|queue| S[LifecycleSpout background thread]
    S --> T[(status current state)]
    S --> V[(events event ledger)]
    S --> P[(event_parents event lineage)]
    T --> A[load_task_error_records]
    T --> B[load_task_result_records]
    V --> C[load_event_record]
    P --> D[load_event_parent_ids]
```

## How to Run

```bash
# Run all
pytest tests/persist/test_lifecycle.py -v

# Match by keyword
pytest tests/persist/test_lifecycle.py -k "lifecycle" -v
pytest tests/persist/test_lifecycle.py -k "success" -v
pytest tests/persist/test_lifecycle.py -k "retry" -v
pytest tests/persist/test_lifecycle.py -k "skip" -v
pytest tests/persist/test_lifecycle.py -k "termination" -v
```

## Notes

- Tests use `monkeypatch.chdir(tmp_path)` to switch the working directory to a temporary directory; the sqlite file is written to `lifecycles/<date>/flow_lifecycle(<time>).sqlite3` inside the temporary directory and cleaned up automatically after the test ends.
- Every case explicitly calls `start()` / `stop()` on the observer; `stop()` commits the remaining transaction and closes the sqlite connection.
- Failure / skip / success only advance `current_event_id`, while `input_event_id` always remains the task input event ID; this lets multiple evolutions of the same task share one status row while the event ledger preserves the full lineage.
- A retry event adds a `task.retry` event and advances `current_event_id` to the `retry_id`, but the status remains `pending`, and a later success / failure continues advancing the pointer.
- `LifecycleInlet` / `LifecycleSpout` are created as an internal pair by `LifecycleObserver`; tests never touch the queue directly, and all enqueuing goes through `LifecycleInlet.send(record)`.
- The related implementation is in `src/celestialflow/persist/core_lifecycle.py` and `src/celestialflow/persist/util_sqlite.py`.
