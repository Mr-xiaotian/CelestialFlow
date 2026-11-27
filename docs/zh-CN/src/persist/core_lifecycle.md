# src/celestialflow/persist/core_lifecycle.py

> 📅 最后更新日期: 2026/11/26

`persist/core_lifecycle.py` 负责任务生命周期（Lifecycle）的持久化：记录任务在整个生命周期中的状态变化（pending → success / failed / skipped，以及重试次数更新），同时把每个生命周期事件本身及其父边血缘写入事件账本，最终落到 `lifecycles/` 目录下的 SQLite 数据库文件。

核心组件为记录类型 `InsertRecord` / `PromoteSuccessRecord` / `PromoteFailedRecord` / `UpdateRetryRecord` / `PromoteSkippedRecord` / `InsertTerminationInputRecord` / `InsertTerminationMergeRecord`、监听器 `LifecycleSpout`、入口 `LifecycleInlet` 与观察者门面 `LifecycleObserver`。

数据库分为两类数据：

- **状态快照**（`status` 表）：以 `input_event_id` 标识一个任务，保存其当前 `status`、结果 / 错误信息与重试次数，`current_event_id` 指向该状态对应的最新事件；
- **事件账本**（`events` + `event_parents` 表）：不可变地记录全部生命周期事件及事件间的父子关系（血缘）。

## 架构设计

### 数据流

```mermaid
flowchart LR
    subgraph EventLayer["观察者层"]
        Hub[ObserverHub] -->|on_event| Obs[LifecycleObserver]
        Obs -->|构造 LifecycleRecord| Inlet[LifecycleInlet]
    end
    Inlet -->|send record| Queue[queue.Queue]
    Queue -->|后台线程轮询| Spout[LifecycleSpout._handle_record]
    Spout -->|事件账本| Events[(events / event_parents)]
    Spout -->|状态快照| Status[(status)]
    Events --- DB[lifecycles/**/*.sqlite3]
    Status --- DB
```

系统采用 **生产者-消费者** 模式：

1. **LifecycleObserver（观察者 + 翻译器）**：继承 `Observer`，在 `on_event()` 中把观测事件翻译为对应的记录 dataclass，经 `LifecycleInlet.send()` 放入线程安全队列；同时负责 spout 的 `start()` / `stop()` 并暴露 `db_path`。
2. **LifecycleInlet（记录入口）**：只继承 `BaseInlet`，提供类型化的 `send(record)`，不直接消费事件、也不操作数据库。
3. **LifecycleSpout（消费者）**：继承 `BaseSpout`，运行在独立后台线程中，根据记录的具体类型写入事件账本并推进 `status` 状态快照。

## 记录类型

所有记录均为 `frozen=True, slots=True` 的只读 dataclass，并且可用 `match` 按类型分派。记录中的 `node` 用于填充事件账本与状态行的节点列。

### InsertRecord

新任务进入节点时写入的 pending 状态，并在事件账本中新增 `task.input` 事件。

| 字段 | 类型 | 说明 |
|------|------|------|
| `input_event_id` | `int` | 任务输入事件 ID（`TaskInputEvent.input_id`） |
| `ts` | `float` | 记录时间戳 |
| `node` | `str` | 节点名称 |
| `task` | `Any` | 任务的 JSON 友好载荷（已经过 `to_persisted_payload`） |
| `parent_ids` | `tuple[int, ...]` | 父事件 ID，默认 `()`；上游投递时为产生该任务的 result 事件 ID |

### PromoteSuccessRecord

将 pending 状态晋升为 success 并写入任务结果，同时在事件账本中新增 `task.success` 事件。

| 字段 | 类型 | 说明 |
|------|------|------|
| `input_event_id` | `int` | 任务输入事件 ID（`TaskSuccessEvent.task_id`） |
| `success_id` | `int` | 成功事件 ID（`TaskSuccessEvent.success_id`） |
| `ts` | `float` | 记录时间戳 |
| `node` | `str` | 节点名称 |
| `result` | `Any` | 任务结果的 JSON 友好载荷 |

### PromoteFailedRecord

将 pending 状态晋升为 failed，并新增 `task.error` 事件。

| 字段 | 类型 | 说明 |
|------|------|------|
| `input_event_id` | `int` | 任务输入事件 ID（`TaskFailEvent.task_id`） |
| `error_id` | `int` | 最终失败事件 ID（`TaskFailEvent.error_id`） |
| `ts` | `float` | 记录时间戳 |
| `node` | `str` | 节点名称 |
| `error_type` | `str` | 异常类型名称（`type(exception).__name__`） |
| `error_message` | `str` | 异常消息（`str(exception)`） |

### UpdateRetryRecord

更新 pending 状态的重试次数与最近一次失败信息，并新增 `task.retry` 事件。

| 字段 | 类型 | 说明 |
|------|------|------|
| `input_event_id` | `int` | 任务输入事件 ID（`TaskRetryEvent.task_id`） |
| `retry_id` | `int` | 重试事件 ID（`TaskRetryEvent.retry_id`） |
| `ts` | `float` | 记录时间戳 |
| `node` | `str` | 节点名称 |
| `retry_times` | `int` | 已重试次数（`TaskRetryEvent.retry_times`） |
| `error_type` | `str` | 最近一次异常类型名称 |
| `error_message` | `str` | 最近一次异常消息 |

### PromoteSkippedRecord

将 pending 状态晋升为 skipped，并新增 `task.skip` 事件。

| 字段 | 类型 | 说明 |
|------|------|------|
| `input_event_id` | `int` | 任务输入事件 ID（`TaskSkipEvent.task_id`） |
| `skip_id` | `int` | 跳过事件 ID（`TaskSkipEvent.skip_id`） |
| `ts` | `float` | 记录时间戳 |
| `node` | `str` | 节点名称 |

### InsertTerminationInputRecord

只写入一条 `termination.input` 事件，不产生状态快照。

| 字段 | 类型 | 说明 |
|------|------|------|
| `termination_id` | `int` | 终止信号事件 ID（`TerminationInputEvent.termination_id`） |
| `ts` | `float` | 记录时间戳 |
| `node` | `str` | 节点名称 |

### InsertTerminationMergeRecord

写入一条 `termination.merge` 事件及其全部父边。

| 字段 | 类型 | 说明 |
|------|------|------|
| `termination_id` | `int` | 合并后的终止信号事件 ID（`TerminationMergeEvent.termination_id`） |
| `ts` | `float` | 记录时间戳 |
| `node` | `str` | 节点名称 |
| `parent_ids` | `tuple[int, ...]` | 参与合并的终止信号事件 ID |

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

`LifecycleInlet.send()` 与 `LifecycleSpout._handle_record()` 都接收该联合类型，由 `match` 按具体类型决定写入语义。

## LifecycleSpout

`LifecycleSpout` 继承 `BaseSpout`，负责管理 SQLite 数据库文件的创建和写入。

### 初始化与启动

```python
class LifecycleSpout(BaseSpout):
    def __init__(self) -> None:
        """初始化生命周期记录监听器。"""
        super().__init__()

        self.db_path: Path | None = None
        self._conn: sqlite3.Connection | None = None
```

启动后（`_before_start()`），会在 `./lifecycles/{date}/` 目录下创建一个 `flow_lifecycle({time}).sqlite3` 文件并建立 sqlite 连接。时间部分取自 `%H-%M-%S-%f` 并截断到毫秒，避免同一秒内多次运行互相覆盖。

```python
from celestialflow.persist import LifecycleSpout

lifecycle_spout = LifecycleSpout()
lifecycle_spout.start()
print(lifecycle_spout.db_path)  # ./lifecycles/2026-11-13/flow_lifecycle(....).sqlite3
lifecycle_spout.stop()
```

`_after_stop()` 会先 `commit()` 再关闭连接，确保剩余事务落盘。

### _handle_record 记录类型

`LifecycleSpout._handle_record(record: LifecycleRecord)` 对每条记录先写事件账本，再按需推进状态快照：

| 记录 | 事件账本 | 状态快照 |
|------|---------|---------|
| `InsertRecord` | `insert_event` 写 `task.input`；`insert_event_parents` 写 `parent_ids` 父边 | `insert_record` 写入 `pending`，`current_event_id = input_event_id` |
| `PromoteSuccessRecord` | `insert_event` 写 `task.success`；父边指向 `input_event_id` | `promote_record_to_success_by_input_event_id`：`status='success'`、写入结果、`current_event_id = success_id`，清空错误字段 |
| `PromoteFailedRecord` | `insert_event` 写 `task.error`；父边指向 `input_event_id` | `promote_record_to_failed_by_input_event_id`：`status='failed'`、写入错误信息、`current_event_id = error_id` |
| `UpdateRetryRecord` | `insert_event` 写 `task.retry`；父边指向 `input_event_id` | `update_retry_by_input_event_id`：保持 `pending`，更新 `retry_times` 与最近一次错误，`current_event_id = retry_id` |
| `PromoteSkippedRecord` | `insert_event` 写 `task.skip`；父边指向 `input_event_id` | `promote_record_to_skipped_by_input_event_id`：`status='skipped'`、`current_event_id = skip_id`，清空错误字段 |
| `InsertTerminationInputRecord` | `insert_event` 写 `termination.input` | 无 |
| `InsertTerminationMergeRecord` | `insert_event` 写 `termination.merge`；`insert_event_parents` 写全部 `parent_ids` 父边 | 无 |

写入语义：

- 连接未初始化（`_conn is None`）时抛 `InitializationError`；
- 事件类型字符串来自 `runtime.util_types.CTreeEvent`（`task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge`）；
- `insert_event_parents` 只为**已存在**的父事件写边，缺失的父事件会被跳过；因此父事件必须先于子事件写入（同一任务的处理顺序天然满足这一点）；
- 各底层写函数返回"是否实际改动记录"的 `bool`，`changed` 以逻辑或累积；仅当 `changed` 为 `True` 时才 `commit()`。

### 状态键与事件指针

`status` 表同时保存两个事件 ID：

- `input_event_id`：任务的稳定身份，等于 `TaskInputEvent.input_id`；所有晋升 / 重试更新都以它为 `WHERE` 条件，且建有唯一索引；
- `current_event_id`：当前状态对应的最新事件 ID，随 success / failed / skipped / retry 推进，同样建有唯一索引。

因此同一条任务状态在更新时不会再改写 `input_event_id`，事件的演进完整保留在 `events` / `event_parents` 中，可由 `load_event_record` / `load_event_parent_ids` 追溯。

### 文件路径

Lifecycle 数据默认保存在 `./lifecycles/` 目录下，按日期归档：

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

- 只继承 `BaseInlet`，**不再是 `Observer`**，不消费事件；
- `send()` 转调 `BaseInlet.send()`，把记录放入绑定 spout 的队列；
- 未绑定 spout 时调用 `send()` 会由 `BaseInlet` 抛 `InitializationError`；
- `bind_spout(spout)` 来自 `BaseInlet`，返回 `self` 以支持链式调用。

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

- `__init__` 内部创建 `LifecycleSpout` 并构造 `LifecycleInlet().bind_spout(spout)`；
- `db_path` 透传 spout 的数据库路径，spout 尚未启动时为 `None`；
- `start()` / `stop()` 分别启动 / 停止 spout 的后台写入循环；
- `on_event()` 按事件类型生成记录，未关心的事件落入 `case _: pass` 被忽略。

### 事件到记录的映射

| 事件 | 生成的记录 | 字段来源 |
|------|-----------|---------|
| `TaskInputEvent` | `InsertRecord` | `input_event_id=event.input_id`、`node=event.node`、`task=to_persisted_payload(event.task)`、`parent_ids=event.parent_ids` |
| `TaskSuccessEvent` | `PromoteSuccessRecord` | `input_event_id=event.task_id`、`success_id=event.success_id`、`node=event.node`、`result=to_persisted_payload(event.result)` |
| `TaskFailEvent` | `PromoteFailedRecord` | `input_event_id=event.task_id`、`error_id=event.error_id`、`node=event.node`、`error_type=type(event.exception).__name__`、`error_message=str(event.exception)` |
| `TaskSkipEvent` | `PromoteSkippedRecord` | `input_event_id=event.task_id`、`skip_id=event.skip_id`、`node=event.node` |
| `TaskRetryEvent` | `UpdateRetryRecord` | `input_event_id=event.task_id`、`retry_id=event.retry_id`、`node=event.node`、`retry_times=event.retry_times`、最近一次错误类型 / 消息 |
| `TerminationInputEvent` | `InsertTerminationInputRecord` | `termination_id=event.termination_id`、`node=event.node` |
| `TerminationMergeEvent` | `InsertTerminationMergeRecord` | `termination_id=event.termination_id`、`node=event.node`、`parent_ids=tuple(event.parent_ids)` |

说明：

- 所有记录的 `ts` 均取记录构造时刻的 `datetime.now().timestamp()`；
- 任务类事件（`TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskSkipEvent` / `TaskRetryEvent`）同时写事件账本并维护状态快照；终止信号事件只写事件账本，不产生状态行；节点 / 图事件被忽略；
- 重试记录保持 `pending` 状态，最终仍由成功 / 失败 / 跳过记录晋升；
- `LifecycleObserver` 只写队列，不直接操作数据库；所有 I/O 都在 `LifecycleSpout` 的后台线程中完成。

## 使用示例

### 通过观察者门面（推荐）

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

实际使用中，`LifecycleObserver` 由 `assembly/core_run.py` 的 `run_local_resources` / `run_reporting_resources` 注册到 hub，并随 hub 的 `start()` / `stop()` 统一启停；上下文本身 `yield None`，数据库路径需通过 `observers.find(LifecycleObserver).db_path` 获取。

### 手动投递记录

```python
from celestialflow.persist import InsertRecord, LifecycleInlet, LifecycleSpout

spout = LifecycleSpout()
spout.start()
inlet = LifecycleInlet().bind_spout(spout)

inlet.send(InsertRecord(input_event_id=1, ts=0.0, node="StageA", task={"x": 1}))

spout.stop()
```

读取已持久化记录请使用 `util_sqlite` 的读取函数：`load_tasks_grouped_by_node`（按 node 分组读取指定状态的记录）、`load_task_error_records`（读取某 node 的 `(task, (error_type, error_message))` 配对）、`load_task_result_records`（读取某 node 的 `(task, result)` 配对）。追溯事件血缘则使用 `load_event_record`（读取单个事件）与 `load_event_parent_ids`（读取某事件的父事件 ID）。

```python
from celestialflow.persist.util_sqlite import load_event_parent_ids, load_event_record

event = load_event_record("lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3", 2)
parents = load_event_parent_ids("lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3", 2)
print(event, parents)
```

## 注意事项

1. **SQLite 存储**：使用 WAL 模式 + `check_same_thread=False`，支持跨线程读写（见 `util_sqlite.connect_db`）。
2. **状态快照 + 事件账本**：`status` 以 `input_event_id` 为稳定身份、`current_event_id` 指向最新事件；`events` / `event_parents` 不可变地记录事件与血缘，二者在 `_handle_record` 中一同写入。
3. **按需 commit**：仅当底层写操作实际改动记录后才 `commit()`；`_after_stop()` 再做一次兜底提交。
4. **Inlet 只写队列**：`LifecycleInlet` 不直接操作数据库，也不消费事件；所有 I/O 在 `LifecycleSpout` 的后台线程中完成。
5. **观察者与入口已拆分**：事件消费统一由 `LifecycleObserver.on_event()` 完成，`LifecycleInlet` 只保留 `send(record)`。
6. **跨包导入**：`Event` / `Observer` / 各 `*Event` 统一通过 `from ..observer import (...)` 包级导入，遵循 `core_*` 跨包导入规则。
