# src/celestialflow/reporter/core_snapshot.py

> 📅 最后更新日期: 2026/12/18

`core_snapshot.py` 负责**周期性状态快照**：`SnapshotTicker` 作为节拍 ticker，按拍从 `MetricsView` 读取整图指标，经 [`util_snapshot.py`](./util_snapshot.md) 的 `to_status_snapshot()` 投影后写入快照 sink（通常是 [`PushObserver`](./core_push.md)），由后台 `PushSpout` 异步发送。

本模块不进行任何网络 IO，也不处理图结束时的终态快照。终态快照与会话下线都由 `PushObserver` 在 `GraphEndEvent` 中补推。

## SnapshotSink

```python
class SnapshotSink(Protocol):
    def push_snapshot(self, snapshot: dict[str, dict[str, Any]]) -> None: ...
```

快照写入目标只需暴露 `push_snapshot()`，从而让快照 ticker 与具体推送实现解耦。`PushObserver` 满足本协议。

## SnapshotTicker

```python
class SnapshotTicker(Ticker):
    def __init__(self, metrics_view: MetricsView, sink: SnapshotSink) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
```

| 参数 | 类型 | 说明 |
|------|------|------|
| `metrics_view` | `MetricsView` | 指标只读视图，通常是 `MetricsObserver` |
| `sink` | `SnapshotSink` | 快照写入目标，通常是 `PushObserver` |

`SnapshotTicker` 继承 `Ticker` 的 `tick_period`（默认 `1`，即每拍推送一次）。实际周期由 `TickClock.interval × tick_period` 决定；可通过 `set_tick_period(n)` 在运行期降低频率。

### 单拍流程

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
    Note over S: PushObserver 将快照包装为<br/>SnapshotRecord 并入队
```

| 方法 | 触发条件 | 行为 |
|------|---------|------|
| `on_tick(event)` | 每个命中的节拍 | `to_status_snapshot(metrics_view.get_graph_metrics())` → `sink.push_snapshot(snapshot)` |
| `start()` / `stop()` | 由 `TickHub` 生命周期驱动 | 未覆写，使用 `Ticker` 的空实现（本 ticker 不持有资源） |

> `event` 参数未使用：触发节奏完全由 `tick_period` 与时钟决定。

## 与终态快照的关系

| 快照 | 触发源 | 负责对象 |
|------|--------|---------|
| 周期快照 | 节拍 | `SnapshotTicker`（本文件） |
| 终态快照 | `GraphEndEvent` | `PushObserver.on_event()`（[`core_push.py`](./core_push.md)） |
| 会话下线 | `GraphEndEvent` | `PushObserver.on_event()`，紧跟终态快照入队 |

图收尾会立即停止时钟，因此末拍与图结束之间的状态变化不会被任何节拍捕获。`PushObserver` 在 `GraphEndEvent` 上读取收敛后的终态指标并补推一次，保证服务端拿到完整终态；由于同一处理器连续入队，快照一定先于 `shutdown_session` 被发送。

## 使用示例

下面的示例用一个记录型 sink 观察投影结果，不涉及网络：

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
    NodeStartEvent(
        node="A", execution_mode="serial", max_workers=1, timestamp=100.0
    )
)
metrics.on_event(
    TaskInputEvent(
        node="A",
        task=1,
        task_repr="1",
        input_id=1,
        parent_ids=(),
        from_node="",
        timestamp=100.0,
    )
)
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
        timestamp=100.1,
    )
)
metrics.on_event(
    NodeEndEvent(
        node="A",
        execution_mode="serial",
        max_workers=1,
        elapsed=0.1,
        timestamp=100.1,
    )
)

sink = RecordingSink()
ticker = SnapshotTicker(metrics, sink)
ticker.on_tick(TickEvent(seq=1, fired_at=0.0, wall_time=0.0))

node = sink.snapshots[0]["A"]
print(node["status"], node["tasks_succeeded"], node["tasks_processed"])
# 2 1 1
```

与 `PushObserver` 组合时，快照会进入 `PushSpout` 队列：

```python
from celestialflow.observer import GraphEndEvent, MetricsObserver
from celestialflow.reporter import PushObserver, SnapshotTicker
from celestialflow.ticker import TickEvent

metrics = MetricsObserver()
observer = PushObserver("demo", "http://127.0.0.1:5005", metrics)
ticker = SnapshotTicker(metrics, observer)

ticker.on_tick(TickEvent(seq=1, fired_at=0.0, wall_time=0.0))
observer.on_event(GraphEndEvent(graph="Demo", elapsed=1.0, timestamp=1.0))
```

未 `start()` 的 `PushObserver` 不会发起网络请求，记录会留在 spout 队列中，便于离线检查。

## 注意事项

1. **只读视图**：ticker 只调用 `MetricsView.get_graph_metrics()`，不修改指标；可以安全地与日志观察者共享同一个 `MetricsObserver`。
2. **不做网络 IO**：`on_tick` 只投影与入队；网络失败由 `PushSpout` 的后台线程处理。
3. **`tick_period` 可调**：默认每拍推送；若服务端压力较大，可调用 `ticker.set_tick_period(n)` 降低频率。
4. **不补终态**：图结束时的终态快照由 `PushObserver` 负责，本 ticker 只做周期快照。
5. **投影逻辑集中在 `util_snapshot`**：修改快照字段时只需改 `to_status_snapshot()`，周期快照与终态快照会同步生效。
