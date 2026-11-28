# src/celestialflow/reporter/util_snapshot.py

> 📅 Last Updated: 2026/11/26

`util_snapshot.py` provides the **metric projection** utility: it converts the `NodeMetrics` mapping returned by `MetricsView.get_graph_metrics()` into the status dictionaries used by the push channel. It is shared by `SnapshotTicker` (periodic snapshots) and `PushObserver` (final-state snapshot at graph end), so it is extracted separately to prevent the two logics from drifting apart.

This module performs pure data conversion only; it does no network IO and holds no state.

## to_status_snapshot

```python
def to_status_snapshot(
    metrics: Mapping[str, NodeMetrics],
) -> dict[str, dict[str, Any]]:
    """
    Projects whole-graph node metrics into the status push payload.

    :param metrics: Mapping from node names to metric snapshots
    :return: Mapping from node names to status dictionaries
    """
```

It emits the following fields per node:

| `NodeMetrics` Field | Snapshot Key | Description |
|--------------------|--------|------|
| `start_time` | `start_time` | Wall-clock time when the node entered the running state |
| `end_time` | `end_time` | Wall-clock time when the node exited the running state |
| `status` | `status` | `NodeStatus` (an `IntEnum`), serialized as an integer in JSON |
| `input_total` | `tasks_input` | Total number of input tasks (external injection + upstream) |
| `succeeded` | `tasks_succeeded` | Number of succeeded tasks |
| `failed` | `tasks_failed` | Number of failed tasks |
| `skipped` | `tasks_skipped` | Number of skipped tasks |
| `processed` | `tasks_processed` | Number of processed tasks (succeeded + failed + skipped) |
| `pending` | `tasks_pending` | Number of pending tasks |
| `upstream_counts` | `upstream_counts` | Number of tasks provided by each upstream node |
| `downstream_counts` | `downstream_counts` | Number of tasks sent to each downstream node |

> `node`, `external_input`, and `upstream_input` do not enter the snapshot separately: the node name is already the key of the outer mapping, and the information about external/upstream input is already aggregated in `tasks_input`.

## Data Flow

```mermaid
flowchart LR
    V["MetricsView<br/>get_graph_metrics()"] --> M["{node: NodeMetrics}"]
    M --> P["to_status_snapshot()"]
    P --> S["{node: {status, tasks_*, ...}}"]
    S --> T["SnapshotTicker<br/>on_tick"]
    S --> O["PushObserver<br/>GraphEndEvent"]
    T --> Q["PushInlet → PushSpout"]
    O --> Q
```

## Usage Example

```python
from celestialflow.reporter.util_snapshot import to_status_snapshot
from celestialflow.runtime.util_types import NodeMetrics, NodeStatus

metrics = {
    "A": NodeMetrics(
        node="A",
        status=NodeStatus.STOPPED,
        start_time=100.0,
        end_time=100.1,
        external_input=2,
        upstream_input=0,
        input_total=2,
        succeeded=2,
        failed=0,
        skipped=0,
        processed=2,
        pending=0,
        upstream_counts={},
        downstream_counts={},
    )
}

print(to_status_snapshot(metrics))
```

Output:

```python
{
    "A": {
        "start_time": 100.0,
        "end_time": 100.1,
        "status": 2,
        "tasks_input": 2,
        "tasks_succeeded": 2,
        "tasks_failed": 0,
        "tasks_skipped": 0,
        "tasks_processed": 2,
        "tasks_pending": 0,
        "upstream_counts": {},
        "downstream_counts": {},
    }
}
```

You can also read directly from a real metrics observer:

```python
from celestialflow.observer import MetricsObserver
from celestialflow.reporter.util_snapshot import to_status_snapshot

metrics = MetricsObserver()
snapshot = to_status_snapshot(metrics.get_graph_metrics())
```

## Notes

1. **Pure function**: the same input always produces the same output, which makes it easy to share between the ticker and the observer paths.
2. **Key names are bound to the reporting protocol**: key names such as `tasks_input` / `tasks_succeeded` go directly into the `snapshot` field of `/api/push_snapshot`, so changes must be synchronized with the remote service.
3. **Count mappings are not deep-copied**: `upstream_counts` / `downstream_counts` reference the dictionaries inside `NodeMetrics` directly; `NodeMetrics` is an immutable snapshot, so callers should not modify these two mappings in the return value.
4. **`status` is an `IntEnum`**: `NodeStatus`, as a subclass of `int`, is serialized as an integer by the JSON encoder of `requests`.
