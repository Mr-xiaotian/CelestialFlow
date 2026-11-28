# src/celestialflow/reporter/core_snapshot.py

> 📅 Last Updated: 2026/11/26

`core_snapshot.py` is responsible for **periodic status snapshots**: `SnapshotTicker` acts as a tick ticker, reads whole-graph metrics from `MetricsView` per tick, projects them through `to_status_snapshot()` from [`util_snapshot.py`](./util_snapshot.md), and writes the result into a snapshot sink (usually [`PushObserver`](./core_push.md)), which the background `PushSpout` sends asynchronously.

This module performs no network IO and does not handle the final-state snapshot when the graph ends. Both the final-state snapshot and the session shutdown are supplemented by `PushObserver` on `GraphEndEvent`.

## SnapshotSink

```python
class SnapshotSink(Protocol):
    def push_snapshot(self, snapshot: dict[str, dict[str, Any]]) -> None: ...
```

The injection target only needs to expose `push_snapshot()`, which decouples the snapshot ticker from the concrete push implementation. `PushObserver` satisfies this protocol.

## SnapshotTicker

```python
class SnapshotTicker(Ticker):
    def __init__(self, metrics_view: MetricsView, sink: SnapshotSink) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
```

| Parameter | Type | Description |
|------|------|------|
| `metrics_view` | `MetricsView` | Read-only view of the metrics, usually a `MetricsObserver` |
| `sink` | `SnapshotSink` | Snapshot write target, usually a `PushObserver` |

`SnapshotTicker` inherits `tick_period` from `Ticker` (default `1`, i.e. push once per tick). The actual period is determined by `TickClock.interval × tick_period`; `set_tick_period(n)` can lower the frequency at runtime.

### Single-Tick Flow

```mermaid
sequenceDiagram
    autonumber
    participant C as TickClock
    participant T as SnapshotTicker
    participant V as MetricsView
    participant S as SnapshotSink

    C->>T: on_tick(TickEvent)
    T->>V: get_graph_metrics()
    V-->>T: {node: NodeMetrics}
    T->>T: to_status_snapshot(...)
    T->>S: push_snapshot(snapshot)
    Note over S: PushObserver wraps the snapshot into<br/>a SnapshotRecord and enqueues it
```

| Method | Trigger Condition | Behavior |
|------|---------|------|
| `on_tick(event)` | Every hit tick | `to_status_snapshot(metrics_view.get_graph_metrics())` → `sink.push_snapshot(snapshot)` |
| `start()` / `stop()` | Driven by the `TickHub` lifecycle | Not overridden; the empty implementation of `Ticker` is used (this ticker holds no resources) |

> The `event` parameter is unused: the trigger rhythm is fully determined by `tick_period` and the clock.

## Relationship with the Final-State Snapshot

| Snapshot | Trigger Source | Responsible Object |
|------|--------|---------|
| Periodic snapshot | Tick | `SnapshotTicker` (this file) |
| Final-state snapshot | `GraphEndEvent` | `PushObserver.on_event()` ([`core_push.py`](./core_push.md)) |
| Session shutdown | `GraphEndEvent` | `PushObserver.on_event()`, enqueued right after the final-state snapshot |

Graph finalization stops the clock immediately, so state changes between the last tick and graph end are not captured by any tick. `PushObserver` reads the converged final-state metrics on `GraphEndEvent` and pushes them once more, ensuring the server receives the complete final state; because the same handler enqueues consecutively, the snapshot is always sent before `shutdown_session`.

## Usage Example

The example below uses a recording sink to observe the projection result and involves no network:

```python
from typing import Any

from celestialflow.observer import (
    MetricsObserver,
    NodeEndEvent,
    NodeStartEvent,
    TaskInputEvent,
    TaskSuccessEvent,
)
from celestialflow.reporter import SnapshotTicker
from celestialflow.ticker import TickEvent


class RecordingSink:
    def __init__(self) -> None:
        self.snapshots: list[dict[str, dict[str, Any]]] = []

    def push_snapshot(self, snapshot: dict[str, dict[str, Any]]) -> None:
        self.snapshots.append(snapshot)


metrics = MetricsObserver()
metrics.on_event(
    NodeStartEvent(node="A", execution_mode="serial", max_workers=1, start_time=100.0)
)
metrics.on_event(TaskInputEvent(node="A", task=1, task_repr="1", input_id=1))
metrics.on_event(
    TaskSuccessEvent(
        node="A",
        task=1,
        task_repr="1",
        result=2,
        result_repr="2",
        elapsed=0.1,
        task_id=1,
        success_id=1,
    )
)
metrics.on_event(
    NodeEndEvent(
        node="A",
        execution_mode="serial",
        max_workers=1,
        elapsed=0.1,
        end_time=100.1,
    )
)

sink = RecordingSink()
ticker = SnapshotTicker(metrics, sink)
ticker.on_tick(TickEvent(seq=1, fired_at=0.0, wall_time=0.0))

node = sink.snapshots[0]["A"]
print(node["status"], node["tasks_succeeded"], node["tasks_processed"])
# 2 1 1
```

When combined with `PushObserver`, the snapshot enters the `PushSpout` queue:

```python
from celestialflow.observer import GraphEndEvent, MetricsObserver
from celestialflow.reporter import PushObserver, SnapshotTicker
from celestialflow.ticker import TickEvent

metrics = MetricsObserver()
observer = PushObserver("demo", "http://127.0.0.1:5005", metrics)
ticker = SnapshotTicker(metrics, observer)

ticker.on_tick(TickEvent(seq=1, fired_at=0.0, wall_time=0.0))
observer.on_event(GraphEndEvent(graph="Demo", end_time=1.0, elapsed=1.0))
```

A `PushObserver` that has not been `start()`ed issues no network request, so the records stay in the spout queue for offline inspection.

## Notes

1. **Read-only view**: the ticker only calls `MetricsView.get_graph_metrics()` and does not modify the metrics; it can safely share the same `MetricsObserver` with a log observer.
2. **No network IO**: `on_tick` only projects and enqueues; network failures are handled by the background thread of `PushSpout`.
3. **`tick_period` is adjustable**: every tick is pushed by default; if the server is under heavy load, call `ticker.set_tick_period(n)` to lower the frequency.
4. **No final-state supplement**: the final-state snapshot at graph end is handled by `PushObserver`; this ticker only produces periodic snapshots.
5. **Projection logic lives in `util_snapshot`**: to change snapshot fields you only need to modify `to_status_snapshot()`, and both periodic and final-state snapshots take effect accordingly.
