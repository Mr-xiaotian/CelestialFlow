# src/celestialflow/reporter/core_push.py

> 📅 最后更新日期: 2026/11/26

`core_push.py` 定义 CelestialFlow 的**推送通道**：把图启动、图结束、任务失败与状态快照表示为独立的不可变记录，由后台线程 `PushSpout` 按记录类型调用不同 HTTP 端点；`PushObserver` 作为门面，把观测事件翻译为记录并入队。

## 核心对象

| 对象 | 类型 | 职责 |
|------|------|------|
| `GraphStartRecord` | `frozen` + `slots` 数据类 | 图元信息推送记录 |
| `GraphEndRecord` | `frozen` + `slots` 数据类 | 会话下线记录，不携带字段 |
| `TaskFailRecord` | `frozen` + `slots` 数据类 | 任务失败推送记录 |
| `SnapshotRecord` | `frozen` + `slots` 数据类 | 图级状态快照推送记录 |
| `PushRecord` | 类型别名 | 四类记录的联合类型 |
| `PushSpout` | `BaseSpout` 子类 | 后台消费队列，按记录类型推送 HTTP 请求 |
| `NullPushSpout` | `BaseSpout` 子类 | 空实现，消费后直接丢弃 |
| `PushInlet` | `BaseInlet` 子类 | 把记录送入绑定的 spout 队列 |
| `PushObserver` | `Observer` 子类 | 门面：事件/快照 → 记录，并管理 spout 启停 |

## 记录类型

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

| 记录 | 来源 | 说明 |
|------|------|------|
| `GraphStartRecord` | `GraphStartEvent` | 图名、图模式、启动时间、是否 DAG、节点、边、源节点、节点元信息 |
| `GraphEndRecord` | `GraphEndEvent` | 只表示「会话下线」；会话标识由 `PushSpout` 统一附加，记录本身无字段 |
| `TaskFailRecord` | `TaskFailEvent` | `task_json` 由 `to_persisted_payload(event.task)` 转换；`error_type` 取异常类名，`error_message` 取 `str(exception)`，`ts` 取当前墙钟时间 |
| `SnapshotRecord` | 周期快照或终态快照 | 节点名称到状态字典的映射 |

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

| 参数 | 说明 |
|------|------|
| `session_id` | 上报会话标识，随每条记录提交；线上字段名为 `session_id` |
| `base_url` | 远程服务基础地址，例如 `http://127.0.0.1:5005` |
| `timeout` | 单次 HTTP 请求超时（秒），默认 `3.0` |

生命周期：

- `_before_start()`：创建复用的 `requests.Session`；
- `_after_stop()`：关闭并清空该会话；
- 若 spout 未启动（`_session is None`），`_push()` 直接返回，记录被静默丢弃。

### 推送分发表

```mermaid
flowchart LR
    Q["PushRecord 队列"] --> M{"isinstance 匹配"}
    M -->|GraphStartRecord| A1["POST /api/push_graph_meta"]
    M -->|GraphEndRecord| A2["POST /api/shutdown_session"]
    M -->|TaskFailRecord| A3["POST /api/push_error"]
    M -->|SnapshotRecord| A4["POST /api/push_snapshot"]
    A1 -->|非 2xx| E["ReporterError"]
    A2 -->|非 2xx| E
    A3 -->|非 2xx| E
    A4 -->|非 2xx| E
```

| 记录 | 端点 | 请求体字段 | 失败异常 |
|------|------|-----------|---------|
| `GraphStartRecord` | `/api/push_graph_meta` | `session_id`、`graph`、`graph_mode`、`start_time`、`is_dag`、`nodes`、`edges`、`source_nodes`、`node_meta` | `ReporterError("Failed to push graph meta: <status>")` |
| `GraphEndRecord` | `/api/shutdown_session` | `session_id` | `ReporterError("Failed to notify shutdown: <status>")` |
| `TaskFailRecord` | `/api/push_error` | `session_id`、`event_id`、`node`、`task_json`、`error_type`、`error_message`、`ts` | `ReporterError("Failed to push error: <status>")` |
| `SnapshotRecord` | `/api/push_snapshot` | `session_id`、`snapshot`、`timestamp`（发送时的 `time.time()`） | `ReporterError("Failed to push snapshot: <status>")` |

> `ReporterError` 由 `BaseSpout` 的后台循环捕获并打印回溯，**不会**终止线程；该条记录被丢弃，后续记录继续推送。

## NullPushSpout

`NullPushSpout` 是 `PushSpout` 的空实现：`_handle_record()` 直接 `return None`，不建立 HTTP 会话、不发请求。用于只需要「入队语义」而不需要网络的场景（例如测试或占位）。

```python
class NullPushSpout(BaseSpout):
    def _handle_record(self, _record: PushRecord) -> None:
        return None
```

## PushInlet

`PushInlet` 只继承 `BaseInlet`：

- 通过 `bind_spout(spout)` 绑定 spout；
- `send(record)` 把一条 `PushRecord` 送入 spout 队列；
- 不负责事件翻译——事件到记录的映射由 `PushObserver` 完成。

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

| 参数 | 说明 |
|------|------|
| `session_id` | 上报会话标识，随记录一并提交给服务端 |
| `base_url` | 远程服务基础地址 |
| `metrics_view` | 指标只读视图，用于在图结束时补推终态快照 |
| `timeout` | 单次推送请求超时（秒），默认 `3.0` |

构造时创建 `PushSpout` 并绑定 `PushInlet`；`start()` / `stop()` 直接转发给 spout。

### 事件映射

| 事件 | 生成的记录 | 说明 |
|------|-----------|------|
| `GraphStartEvent` | `GraphStartRecord` | 图元信息、节点/边/源节点、节点元信息 |
| `GraphEndEvent` | `SnapshotRecord` → `GraphEndRecord` | 先补推终态快照，再通知会话下线；服务端收到下线后把会话标记为已结束，但会话数据与错误库仍保留 |
| `TaskFailEvent` | `TaskFailRecord` | 失败任务信息与异常摘要 |
| 其他事件 | 无 | `case _: pass`，静默忽略 |

> `GraphEndEvent` 的两个记录在**同一处理器内连续入队**，因此终态快照一定先于 `shutdown_session` 被发送，不依赖观察者注册顺序。

### 供 ticker 使用

`push_snapshot(snapshot)` 不依赖观察者事件，由 `SnapshotTicker` 按拍调用：它把快照包装成 `SnapshotRecord` 并入队，不做网络 IO。

## 使用示例

### 通过 `PushObserver` 处理事件

未 `start()` 时不会发起网络请求，记录留在队列中，可离线检查：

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

queue = observer._spout.get_queue()  # 仅用于演示/测试；生产代码不要访问内部字段
print(type(queue.get()).__name__)    # GraphStartRecord
print(type(queue.get()).__name__)    # SnapshotRecord
print(type(queue.get()).__name__)    # GraphEndRecord
```

### 直接使用记录与 `NullPushSpout`

```python
from celestialflow.reporter import (
    GraphStartRecord,
    NullPushSpout,
    PushInlet,
    SnapshotRecord,
    TaskFailRecord,
)


class PrintSpout(NullPushSpout):
    """打印记录类型，但不发送 HTTP 请求。"""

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

输出（顺序与入队顺序一致）：

```text
GraphStartRecord
TaskFailRecord
SnapshotRecord
```

## 注意事项

1. **记录不可变**：所有记录都是 `frozen=True, slots=True` 的数据类，构造后不可修改；发送线程只读取。
2. **推送失败会丢记录**：当前没有重试队列；单条失败只打印回溯并丢弃。
3. **会话由 spout 管理**：`PushSpout` 在 `start()` 时创建 `requests.Session`，在 `stop()` 时关闭；调用方不要复用其内部会话。
4. **记录顺序即队列顺序**：`BaseSpout.stop()` 把终止信号放在队尾，因此调用 `stop()` 前已入队的记录会先被处理完。
5. **`push_snapshot` 不做网络 IO**：它只负责把快照包装成 `SnapshotRecord` 并入队，真正的发送在 `PushSpout` 后台线程中完成。
6. **图结束顺序固定**：终态快照与下线通知由同一个 `PushObserver` 连续入队，顺序不依赖 `assembly` 的观察者注册顺序。
