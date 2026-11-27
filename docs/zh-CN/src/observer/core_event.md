# src/celestialflow/observer/core_event.py

> 📅 最后更新日期: 2026/11/26

`core_event.py` 定义了观察者体系中的**全部事件类型**。它们作为 `Observer.on_event()` 的入参，描述任务 / 节点 / 任务图生命周期的各类变化。所有事件均继承统一基类 `Event`，且为 `frozen=True, slots=True` 的只读 `dataclass`。

## 类层次

```mermaid
classDiagram
    class Event {
        <<base>>
        __slots__ = ()
    }
    class NodeStartEvent
    class NodeEndEvent
    class TaskInputEvent
    class TaskSuccessEvent
    class TaskFailEvent
    class TaskSkipEvent
    class TaskRetryEvent
    class TerminationInputEvent
    class TerminationMergeEvent
    class GraphStartEvent
    class GraphEndEvent

    Event <|-- NodeStartEvent
    Event <|-- NodeEndEvent
    Event <|-- TaskInputEvent
    Event <|-- TaskSuccessEvent
    Event <|-- TaskFailEvent
    Event <|-- TaskSkipEvent
    Event <|-- TaskRetryEvent
    Event <|-- TerminationInputEvent
    Event <|-- TerminationMergeEvent
    Event <|-- GraphStartEvent
    Event <|-- GraphEndEvent
```

`Event` 仅提供类型标识，使用 `__slots__ = ()` 不携带任何状态；各具体事件自身是 `slots` 数据类，因此继承不会带来额外的 `__dict__` 开销。

## 事件一览

| 事件 | 字段 | 触发时机 |
|------|------|----------|
| `NodeStartEvent` | `node`、`execution_mode`、`max_workers`、`start_time` | 节点启动 |
| `NodeEndEvent` | `node`、`execution_mode`、`max_workers`、`elapsed`、`end_time` | 节点结束 |
| `TaskInputEvent` | `node`、`task`、`task_repr`、`input_id`、`parent_ids`、`from_node` | 任务进入节点输入队列 |
| `TaskSuccessEvent` | `node`、`task`、`task_repr`、`result`、`result_repr`、`elapsed`、`task_id`、`success_id` | 任务成功处理 |
| `TaskFailEvent` | `node`、`task`、`task_repr`、`exception`、`task_id`、`error_id` | 任务最终失败 |
| `TaskSkipEvent` | `node`、`task`、`task_repr`、`task_id`、`skip_id` | 任务被跳过 |
| `TaskRetryEvent` | `node`、`task`、`task_repr`、`exception`、`task_id`、`retry_times`、`retry_id` | 任务失败但触发重试 |
| `TerminationInputEvent` | `node`、`termination_id` | 终止信号进入输入队列 |
| `TerminationMergeEvent` | `node`、`parent_ids`、`termination_id` | 多来源终止信号被合并 |
| `GraphStartEvent` | `graph`、`graph_mode`、`start_time`、`is_dag`、`nodes`、`edges`、`source_nodes`、`node_meta` | 任务图启动 |
| `GraphEndEvent` | `graph`、`end_time`、`elapsed` | 任务图结束 |

`TaskInputEvent` 的 `parent_ids`（默认 `()`）与 `from_node`（默认 `None`）是仅有的带默认值字段，其余字段均为必填。

## 字段说明

### 通用字段

- `node`：节点名称，标识事件所属节点。
- `task`：原始任务数据（`Any`）；`task_repr` 为其可读字符串表示。

### 事件 ID 字段

- `input_id`：当前输入事件 ID。
- `task_id`：任务输入事件 ID（与 `TaskInputEvent.input_id` 对应）。
- `success_id` / `error_id` / `skip_id` / `retry_id`：成功 / 错误 / 跳过 / 重试事件各自的事件 ID。
- `termination_id`：终止信号事件 ID。
- `parent_ids`：父事件 ID 列表。`TaskInputEvent.parent_ids` 为 `tuple[int, ...]`，记录该输入事件的上游事件；`TerminationMergeEvent.parent_ids` 为 `list[int]`，记录参与合并的各终止信号事件 ID。

### 任务来源与事件血缘

- `from_node`：上游来源节点名称；`None` 表示由外部直接注入。此字段是 `MetricsObserver` 区分外部注入与上游投递的依据，`LogObserver` 也用它决定日志中的来源文本（`"external"`）。
- `parent_ids`（`TaskInputEvent`）：上游事件血缘。外部直接注入时为空元组；上游节点投递时由 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 填入 `(result_id,)`，即产生该任务的 result 事件 ID。`LifecycleObserver` 将其写入 SQLite 的 `event_parents` 表，与 `events` 事件账本共同还原任务事件链。

### 生命周期时间戳

- `start_time`：节点 / 任务图启动的墙钟时间（秒），由 `NodeStartEvent` / `GraphStartEvent` 携带。
- `end_time`：节点 / 任务图结束的墙钟时间（秒），由 `NodeEndEvent` / `GraphEndEvent` 携带。
- `elapsed`：节点 / 任务图 / 单次任务运行耗时（秒）。

时间戳在构造事件时一次性写入，下游观察者（如 `MetricsObserver`）直接读取事件字段，不再自行调用 `time.time()` 采样。

### 图元信息（`GraphStartEvent`）

- `graph`：任务图名称。
- `graph_mode`：任务图运行模式。
- `start_time`：任务图启动时间。
- `is_dag`：是否为 DAG 任务图。
- `nodes`：任务图节点名称列表。
- `edges`：任务图边邻接表（`{from_name: [to_name, ...]}`）。
- `source_nodes`：源节点名称列表。
- `node_meta`：各节点的构建期元信息。

`GraphStartEvent` 的 `nodes` / `edges` / `source_nodes` 由 `LogObserver` 交给 `persist.util_render.render_structure_list` 渲染为树形文本写入日志。

## 定义示例

```python
from dataclasses import dataclass
from typing import Any


class Event:
    """所有观测事件的基类。"""

    __slots__ = ()


@dataclass(frozen=True, slots=True)
class TaskSuccessEvent(Event):
    node: str
    task: Any
    task_repr: str
    result: Any
    result_repr: str
    elapsed: float
    task_id: int
    success_id: int
```

所有具体事件均使用 `frozen=True, slots=True`，即不可变（构造后字段不可改、可哈希）且通过 `__slots__` 节省内存。

## 使用示例

```python
from celestialflow.observer import (
    Event,
    Observer,
    ObserverHub,
    TaskFailEvent,
    TaskSuccessEvent,
)


class MyObserver(Observer):
    def on_event(self, event: Event) -> None:
        match event:
            case TaskSuccessEvent():
                print(f"{event.node} 成功: {event.result_repr}")
            case TaskFailEvent():
                print(f"{event.node} 失败: {event.exception}")
            case _:
                pass


hub = ObserverHub()
hub.add_observer(MyObserver())
```

## 注意事项

1. **只读事件**：事件均为不可变 `dataclass`，观察者不应修改事件内部字段。
2. **由框架构造**：事件由节点 / 任务图在对应时机构造，并调用 `hub.on_event(...)` 广播，一般无需手动构造（测试中可直接构造并投递给观察者）。
3. **统一基类**：所有事件继承 `Event`，因此观察者可以只写一个 `def on_event(self, event: Event)` 入口，再按具体类型分派。
