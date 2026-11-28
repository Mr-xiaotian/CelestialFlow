# tests/reporter/test_snapshot.py

> 📅 Last Updated: 2026/11/26

## Purpose

Verifies the status snapshot pipeline of the reporter module:

- `to_status_snapshot()` projects a `NodeMetrics` mapping into a push payload;
- `SnapshotTicker.on_tick()` reads the whole-graph metrics once and enqueues one `SnapshotRecord` via `PushObserver.push_snapshot()`;
- `PushSpout` pushes the snapshot record to `/api/push_snapshot`.

> The supplementary final-status snapshot at graph end is handled by `PushObserver.on_event(GraphEndEvent)`; the related cases are in `test_push.md` and are not covered by this file.

## Core Test Objects

| Object | Source | Description |
|------|------|------|
| `to_status_snapshot(metrics)` | `celestialflow.reporter.util_snapshot` | Pure projection function from node metrics to a status dictionary |
| `SnapshotTicker(metrics_view, sink)` | `celestialflow.reporter` | A `Ticker` subclass; on each beat it projects the whole-graph metrics once and calls `sink.push_snapshot()` |
| `PushObserver` | `celestialflow.reporter` | Satisfies the `SnapshotSink` protocol; `push_snapshot()` wraps the snapshot as a `SnapshotRecord` and enqueues it |
| `PushSpout` / `SnapshotRecord` | `celestialflow.reporter` | Snapshot record and push spout |
| `NodeMetrics` / `NodeStatus` | `celestialflow.runtime.util_types` | Metrics snapshot and node status enum |
| `TickEvent` | `celestialflow.ticker` | Constructed directly, without starting a clock |

## Key Fakes and Helper Functions

| Name | Purpose |
|------|------|
| `FakeMetricsView` | A read-only view stand-in implementing `get_node_metrics()` / `get_graph_metrics()`; `graph_calls` records the number of `get_graph_metrics()` calls |
| `FakePushSession` | A `requests.Session` stand-in that records POSTs; `post()` returns a fixed successful response |
| `make_metrics(node, *, succeeded=0)` | Builds `NodeMetrics` in `NodeStatus.RUNNING`: `start_time=1.0`, `end_time=0.0`, with `external_input` / `input_total` / `succeeded` / `processed` all equal to `succeeded`, failure / skip / pending counts 0, and empty upstream / downstream count dictionaries |
| `make_event(seq)` | Builds a `TickEvent` with fixed time fields |

## Test Coverage Matrix

| Case | Coverage Target |
|------|---------|
| `test_to_status_snapshot_projects_node_metrics` | The key set and field mapping of the projection output |
| `test_handler_enqueues_snapshot_record` | `SnapshotTicker.on_tick` enqueues one `SnapshotRecord` and reads the whole-graph metrics only once |
| `test_spout_pushes_snapshot_to_push_snapshot_endpoint` | The URL and payload of `POST /api/push_snapshot` (`session_id` / `snapshot` / `timestamp`) |

## Key Behavior Details

### Projection Fields

`to_status_snapshot` outputs the following keys for each node:

| Output Key | Source `NodeMetrics` Field |
|--------|------------------------|
| `start_time` | `start_time` |
| `end_time` | `end_time` |
| `status` | `status` (a `NodeStatus` enum; tests compare directly against `NodeStatus.RUNNING`) |
| `tasks_input` | `input_total` |
| `tasks_succeeded` | `succeeded` |
| `tasks_failed` | `failed` |
| `tasks_skipped` | `skipped` |
| `tasks_processed` | `processed` |
| `tasks_pending` | `pending` |
| `upstream_counts` | `upstream_counts` |
| `downstream_counts` | `downstream_counts` |

The test asserts that the key set is `{"s1"}`, and checks `start_time` / `end_time` / `status` / `tasks_input` / `tasks_succeeded` / `upstream_counts` / `downstream_counts`; the remaining fields are guaranteed by the same dictionary comprehension.

### Beat-Triggered Path

```mermaid
flowchart LR
    Tick[SnapshotTicker.on_tick] --> View[FakeMetricsView.get_graph_metrics]
    View --> Proj[to_status_snapshot]
    Proj --> Sink[PushObserver.push_snapshot]
    Sink --> Q[(SnapshotRecord queue)]
    Q --> Spout[PushSpout._handle_record]
    Spout --> API["POST /api/push_snapshot"]
```

- `SnapshotTicker.on_tick` → `to_status_snapshot(metrics_view.get_graph_metrics())` → `sink.push_snapshot(snapshot)`.
- The test asserts that what is taken from `observer._spout.get_queue()` is a `SnapshotRecord`, that `record.snapshot["s1"]["tasks_succeeded"] == 2`, and that `view.graph_calls == 1`, proving that one trigger reads the whole-graph metrics only once.
- `SnapshotTicker` only performs projection and enqueueing, with no network IO.

### Push Payload

- Endpoint: `{base_url}/api/push_snapshot`.
- Payload: `{"session_id": ..., "snapshot": {...}, "timestamp": time.time()}`.
- The test first calls `observer.push_snapshot({"s1": {"status": 1}})` to enqueue, then synchronously takes the record out and hands it to `PushSpout._handle_record`, asserting `payload["snapshot"] == {"s1": {"status": 1}}` and `payload["timestamp"] > 0`.

## How to Run

```bash
# Run all
uv run pytest tests/reporter/test_snapshot.py -v

# Projection function only
uv run pytest tests/reporter/test_snapshot.py -k "status_snapshot" -v

# Handler only
uv run pytest tests/reporter/test_snapshot.py -k "handler" -v

# Endpoint pushing only
uv run pytest tests/reporter/test_snapshot.py -k "endpoint" -v
```

## Notes

- The tests do not start a `TickClock`; they call `on_tick` directly, so there is no timing jitter.
- `FakeMetricsView.graph_calls` is used to confirm that one trigger reads the whole-graph metrics only once, avoiding duplicate snapshots inside the handler that would cause payload inconsistency or extra overhead.
- The second argument of `SnapshotTicker` is the `SnapshotSink` protocol, and the tests pass in `PushObserver`; after enqueueing, the record is taken out synchronously through its internal spout queue.
- `spout._session` is assigned a fake session directly to bypass `start()`, consistent with the approach in `test_push.py`.
- The related implementation is in `src/celestialflow/reporter/core_snapshot.py` and `src/celestialflow/reporter/util_snapshot.py`; for the semantics, see `docs/zh-CN/src/reporter/core_snapshot.md`.
