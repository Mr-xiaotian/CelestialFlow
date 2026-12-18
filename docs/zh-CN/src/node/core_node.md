# src/celestialflow/node/core_node.py

> 📅 最后更新日期: 2026/12/18

`core_node.py` 定义了 CelestialFlow 节点层的核心基类 `BaseTaskNode[T, R, Y]`。它把"队列通信 / 任务调度 / 事件追踪 / 观察者回调"等运行期关注点集中到一个对象中，并暴露 `run` / `start` 等入口方法给上层 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 复用。

> ⚠️ `BaseTaskNode` 是**内部基类**，**不作为公共 API 导出**。仅 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 三个节点类是用户可见的。

## 核心对象

### `BaseTaskNode[T, R, Y]`

三个泛型参数分别表示：输入任务类型 `T`、`func` 的直接返回类型 `R`、向下游发送的结果类型 `Y`。

| 字段 | 类型 | 说明 |
|------|------|------|
| `_dispatch` | `TaskDispatch[T, R, Y]` | 任务调度器（内部组件），由 `__init__` 创建 |
| `task_queue` | `TaskInQueue[T]` | 输入任务队列 |
| `yield_queue` | `TaskOutQueue[Y]` | 输出结果队列（对下游节点） |
| `ctree_client` | `EventClient` | 事件客户端（ctree），默认 `LocalEventClient()` |
| `observers` | `ObserverHub` | 观察者分发中心，通过 `add_observer()` 注册 `Observer` |
| `tickers` | `TickHub` | 节拍分发中心，通过 `add_ticker()` 注册 `Ticker`；独立运行时由节点时钟驱动，图调度时被图级 hub 收纳 |
| `func` | `Callable[[T], R]` 或 `Callable[[T], Awaitable[R]]` | 实际执行任务的回调 |
| `execution_mode` | `str` | `'serial'` / `'thread'` / `'async'`，默认 `'serial'` |
| `max_workers` | `int` | 最大并发工作数（默认 `min(32, cpu_count+4)`） |
| `max_retries` | `int` | 单任务最大重试次数（`1` 表示"原始一次 + 重试一次"）；构造时以 `max(max_retries, 0)` 夹取，负值统一视为 `0` |
| `retry_exceptions` | `tuple[type[Exception], ...]` | 可重试的异常类型集合，通过 `set_retry_exceptions` 注册 |
| `max_queue_size` | `int` | 输入队列容量上限（`0` 表示无界） |
| `max_info` | `int` | 日志中每条任务字符串的最大长度（默认 `50`） |
| `skip_func` | `Callable[[T], bool] | None` | 任务跳过判定函数，默认 `None` 表示不跳过 |
| `delay_func` | `Callable[[int], float] | None` | 重试延迟函数，接收当前失败次数 `fail_times` 并返回等待秒数，默认 `None` 表示不等待 |
| `_name` | `str` | 节点 / 管理器名称 |

> 节点**不持有** lifecycle 数据库路径字段：需要读取持久化结果时，`_find_lifecycle_db_path()` 会通过 `self.observers.find(LifecycleObserver)` 递归查找 observer hub（可穿透嵌套的图级 hub）并取其 `db_path`。

```mermaid
classDiagram
    class BaseTaskNode {
        +TaskDispatch _dispatch
        +TaskInQueue task_queue
        +TaskOutQueue yield_queue
        +EventClient ctree_client
        +ObserverHub observers
        +TickHub tickers
        +Callable func
        +str execution_mode
        +int max_workers
        +int max_retries
        +int max_queue_size
        +int max_info
        +Callable skip_func
        +Callable delay_func
        +set_name(name)
        +set_execution_mode(mode)
        +set_retry_exceptions(*exceptions)
        +set_ctree(client)
        +set_skip_func(func)
        +set_delay_func(func)
        +add_observer(observer)
        +add_ticker(ticker)
        +get_tickers()
        +get_name()
        +get_metrics()
        +get_meta()
        +get_repr(task)
        +connect_to(next_node)
        +put_task(task)
        +put_signal()
        +drain_task_queue()
        +run(task_source, log_level, interval)
        +run_async(task_source, log_level, interval)
        +restore_db(db_path, log_level, interval)
        +prepare_start()
        +finish_start(start_perf)
        +start()
        +start_async()
        +on_task_start(envelope)
        +on_task_fail(envelope, exception)
        +on_task_skip(envelope)
        +on_task_retry(envelope, exception, fail_times, delay_time)
        +on_task_success(envelope, result, start_perf)*
        +get_success_pairs()
        +get_error_pairs()
    }
```

> 注意：节点**不再持有 `TaskMetrics`**。计数与统计由 `MetricsObserver` 依据事件维护（独立运行时由图/节点装配入口注册，见下），`BaseTaskNode` 自身只通过 `observers` 广播事件。

## 初始化

```python
def __init__(
    self,
    name: str,
    func: Callable[[T], R] | Callable[[T], Awaitable[R]],
    *,
    execution_mode: str = "serial",
    max_workers: int | None = None,
    max_retries: int = 1,
    max_queue_size: int = 0,
    max_info: int = 50,
    skip_func: Callable[[T], bool] | None = None,
    delay_func: Callable[[int], float] | None = None,
): ...
```

`__init__` 的关键行为：

1. 通过 `set_name` 写入名称，通过 `_set_func` 校验回调签名（必须只接受 1 个位置参数），否则抛 `ConfigurationError`；
2. `set_skip_func` 注册任务跳过判定函数（同样要求单位置参数），`None` 表示不跳过；
3. `set_delay_func` 注册重试延迟函数（同样要求单位置参数），`None` 表示不等待；
4. `set_execution_mode` 校验模式合法性；若 `execution_mode == "async"` 但 `func` 不是 `iscoroutinefunction`，抛 `ConfigurationError`；
5. 初始化 `max_workers / max_retries / max_queue_size / max_info`：`max_workers` 缺省时取 `min(32, (os.cpu_count() or 1) + 4)`；`max_retries` 通过 `max(max_retries, 0)` 夹取，负值按 `0` 处理；随后预置 `retry_exceptions` 为空元组；
6. 默认安装 `LocalEventClient()`，可通过后续 `set_ctree(...)` 替换；
7. 实例化 `TaskDispatch(cast(BaseTaskNode[T, R, Y], self), self.func, self.max_workers)` 为 `_dispatch`，并新建 `TaskInQueue(out_name 已移除，仅传 maxsize)` / `TaskOutQueue()` / `ObserverHub` / `TickHub`；
8. 不设置任何 lifecycle 路径字段：持久化观察者由 `run_local_resources`（独立运行）或图级观察者（图调度）注册到 `observers`，读取结果时再通过 `observers.find(...)` 定位。

## 配置 setter 与注册方法

| 方法 | 作用 | 抛错 |
|------|------|------|
| `set_name(name)` | 写入节点 / 管理器名称 | — |
| `set_execution_mode(execution_mode)` | 切换 `'serial'` / `'thread'` / `'async'` | `InvalidOptionError`（模式非法）、`ConfigurationError`（`async` 但 `func` 非协程） |
| `set_ctree(ctree_client)` | 替换事件客户端 | — |
| `set_retry_exceptions(*exceptions)` | 追加可重试的异常类型到 `retry_exceptions` | — |
| `set_skip_func(skip_func)` | 设置任务跳过判定函数 | `ConfigurationError`（参数数量 ≠ 1）、`CallableParameterKindError`（含 VAR/KEYWORD 参数） |
| `set_delay_func(delay_func)` | 设置重试延迟函数，接收入参 `fail_times` 并返回等待秒数 | `ConfigurationError`（参数数量 ≠ 1）、`CallableParameterKindError`（含 VAR/KEYWORD 参数） |
| `add_observer(observer)` | 注册 `Observer` 到 `ObserverHub` | — |
| `add_ticker(ticker)` | 注册节点级 `Ticker` 到 `TickHub` | — |
| `_set_func(func)` | 写入并校验 `func` 签名 | `ConfigurationError`（参数数量 ≠ 1）、`CallableParameterKindError`（含 VAR/KEYWORD 参数） |

> 所有 setter 必须在 `start()` / `start_async()` 之前调用，**不保证**在 `start` 之后再次修改有效。

## 模板方法与查询

`BaseTaskNode` 暴露一个**抽象钩子**供 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 覆写：

| 方法 | 作用 |
|------|------|
| `on_task_success(task_envelope, result, start_perf) -> None` | 当 worker 成功拿到结果时，节点需要做"事件广播 + 下游分发"等操作；新建的 `BaseTaskNode` 直接抛 `NotImplementedError` |

`TaskDispatch` 还会调用基类提供的任务生命周期方法（见后文「结果 / 事件 / 错误处理」）：
`on_task_start(task_envelope)`、`on_task_fail(task_envelope, exception)`、`on_task_skip(task_envelope)`、`on_task_retry(task_envelope, exception, fail_times, delay_time)`。

辅助查询方法：

- `get_name() -> str`：返回节点名称。
- `get_tickers() -> TickHub`：返回节点自身的节拍 hub，可用于外部注册 ticker 或查询。
- `get_metrics() -> MetricsView | None`：通过 `observers.find(MetricsObserver)` 获取当前指标只读视图；独立运行时返回节点自身视图，图调度时返回图级视图；尚未开始运行前返回 `None`。
- `get_meta() -> dict[str, Any]`：返回构建期元信息 `{"class_name", "execution_mode", "max_workers"}`（类名直接取 `self.__class__.__name__`），随图结构一次性上报。
- `get_repr(task) -> str`：用 `format_repr(task, self.max_info)` 包裹为 `"(...)"` 可读字符串。
- `get_retry_error_type_names() -> set[str]`：返回 `retry_exceptions` 中各类的 `__name__` 集合，用于 `restore_db` 按错误类型过滤。
- `get_success_pairs() -> list[tuple[T, R]]`：通过 `_find_lifecycle_db_path()` 定位 lifecycle 库，读取成功 `(task, result)` 记录。**独立运行与图级调度下均可用**；仅当找不到 `LifecycleObserver`（或其 `db_path` 尚未就绪）时返回空列表。
- `get_error_pairs() -> list[tuple[T, PersistedError]]`：同样从 lifecycle 库读取失败记录并包装为 `PersistedError`；可用条件与 `get_success_pairs()` 相同。

> 运行期状态由 `MetricsObserver` 的快照视图（`MetricsView.get_node_metrics()`）提供；lifecycle 库路径通过观察者 hub 递归查找获得（`_find_lifecycle_db_path()`）。

## 绑定下游

`connect_to(next_node)` 建立当前节点到下游的传输连接：

```python
def connect_to(self, next_node: BaseTaskNode[Any, Any, Any]) -> None:
    self.yield_queue.add_queue(next_node.get_name(), next_node.task_queue)
    next_node.task_queue.add_source_name(self.get_name())
```

绑定只建立节点与队列之间的数据通路。上下游传输计数**不再共享计数器对象**，而是由 `MetricsObserver` 在收到 `TaskInputEvent` 时推导（上游投递同时计入接收方上游计数与来源方下游计数）。因此 `connect_to` 只做绑定，不参与计数。

## 任务注入

| 方法 | 行为 |
|------|------|
| `put_task(task)` | 把单个任务封装成 `TaskEnvelope(task, input_id)`，其中 `input_id` 由 `ctree_client.emit(CTreeEvent.TASK_INPUT)` 生成；随后入队并广播 `TaskInputEvent`（`parent_ids=()`、`from_node=""`、`timestamp=time.time()`，空字符串表示外部直接注入） |
| `put_signal()` | 用 `ctree_client.emit(CTreeEvent.TERMINATION_INPUT)` 生成 `termination_id`，构造 `TerminationSignal(termination_id, source="input")` 放入队列，并广播 `TerminationInputEvent`（携带 `timestamp=time.time()`） |
| `drain_task_queue()` | 清空任务队列，将每条遗留任务按 `UnconsumedError()` 走 `on_task_fail` |

## 入口方法

### `run(task_source, *, if_put_signal=True, log_level=DEFAULT_LOG_LEVEL, interval=DEFAULT_TICK_INTERVAL)`

```python
def run(
    self,
    task_source: Iterable[T],
    *,
    if_put_signal: bool = True,
    log_level: str = DEFAULT_LOG_LEVEL,
    interval: float = DEFAULT_TICK_INTERVAL,
) -> None:
    error_list: list[Exception] = []
    try:
        with run_local_resources(
            self.observers,
            self.tickers,
            log_level=log_level,
            interval=interval,
        ):
            for task in task_source:
                self.put_task(task)
            if if_put_signal:
                self.put_signal()
            self.start()
    except Exception as exception:
        error_list.append(exception)
    if error_list:
        raise ExceptionGroup("Errors occurred during run", error_list)
```

参数：

| 参数 | 类型 | 默认值 | 说明 |
|------|------|--------|------|
| `task_source` | `Iterable[T]` | 必填 | 待注入的任务源 |
| `if_put_signal` | `bool` | `True` | 注入完任务后是否自动 `put_signal()` |
| `log_level` | `str` | `DEFAULT_LOG_LEVEL`（`"INFO"`） | `LogObserver` 的日志过滤级别，原样透传给 `run_local_resources` |
| `interval` | `float` | `DEFAULT_TICK_INTERVAL`（`1.0` 秒） | 节拍时钟的基准周期，作为 `run_local_resources` 驱动节点 `tickers` 的时钟间隔 |

`run_local_resources`（位于 `celestialflow.assembly`）负责装配单节点运行期资源：创建并注册 `MetricsObserver`，装配 `LifecycleObserver` / `LogObserver`（各自持有并启停 spout），并用 `TickClock(interval, self.tickers)` 驱动节点自身的节拍 hub。该上下文管理器只产出 `None`，不返回 lifecycle 数据库路径——`get_success_pairs()` / `get_error_pairs()` 会在需要时通过 `observers.find(LifecycleObserver)` 取回。`log_level` 会被 `normalize_log_level` 规范化（忽略大小写与首尾空白），非法级别抛 `InvalidOptionError`，非字符串抛 `ConfigurationError`。

### `async run_async(task_source, *, if_put_signal=True, log_level=DEFAULT_LOG_LEVEL, interval=DEFAULT_TICK_INTERVAL)`

异步版本，参数含义与 `run` 完全一致（含 `log_level` / `interval` 透传），区别是最后调用 `await self.start_async()`，同样在 `run_local_resources(self.observers, self.tickers, log_level=log_level, interval=interval)` 上下文内执行。

### `restore_db(db_path, statuses=None, *, filter_by_error_type=False, log_level=DEFAULT_LOG_LEVEL, interval=DEFAULT_TICK_INTERVAL)`

从 sqlite 数据库加载上次未完成的任务并重放：

1. `statuses` 默认 `["failed", "pending"]`；
2. 通过 `load_tasks_grouped_by_node(db_path, statuses)` 按节点名取出记录；
3. 当 `filter_by_error_type=True` 时，用 `get_retry_error_type_names()` 过滤 `error_type`（`pending` 记录始终保留）；
4. 取出 `record["task_json"]` 后调用 `self.run(tasks, log_level=log_level, interval=interval)`，即 `log_level` / `interval` 会继续透传到独立运行入口。

### `start()`

- 准备阶段 `prepare_start()` 通过 `observers.on_event(NodeStartEvent(...))` 广播启动事件（含 `execution_mode` / `max_workers` / `timestamp=time.time()`）；
- 根据 `execution_mode` 选择 `_dispatch.dispatch_serial()` / `_dispatch.dispatch_thread()`；`async` 走 `start_async`，否则抛 `InvalidOptionError`；
- 收尾阶段 `finish_start(start_perf)` 通过 `observers.on_event(NodeEndEvent(...))` 广播结束事件（含 `elapsed` 与 `timestamp=time.time()`）；
- 任何阶段异常最终会被聚合成 `ExceptionGroup("Errors occurred during execution", ...)` 抛出。

### `async start_async()`

- 仅当 `execution_mode == "async"` 合法，否则抛 `InvalidOptionError`；
- 内部 `await self._dispatch.dispatch_async()`，收尾同样通过 `observers.on_event(NodeEndEvent(...))` 广播（携带 `elapsed` 与 `timestamp`）。

## 结果 / 事件 / 错误处理

| 方法 | 作用 |
|------|------|
| `on_task_success(envelope, result, start_perf)` | 抽象钩子，由子类实现成功处理 |
| `on_task_start(envelope)` | 广播 `TaskStartEvent`（含 `task` / `task_repr` / `task_id` / `timestamp`）；每个任务真正开始执行时只广播一次，被跳过的任务不广播，重试也不会重复广播 |
| `on_task_fail(envelope, exception)` | 用 `ctree_client.emit(CTreeEvent.TASK_ERROR, parents=[task_id])` 生成 `error_id`，再 `observers.on_event(TaskFailEvent(...))`（携带 `timestamp`） |
| `on_task_skip(envelope)` | 用 `ctree_client.emit(CTreeEvent.TASK_SKIP, parents=[task_id])` 生成 `skip_id`，再 `observers.on_event(TaskSkipEvent(...))`（携带 `timestamp`） |
| `on_task_retry(envelope, exception, fail_times, delay_time)` | 用 `ctree_client.emit(CTreeEvent.TASK_RETRY, parents=[task_id])` 生成 `retry_id`，再 `observers.on_event(TaskRetryEvent(...))`（含 `fail_times`、`delay_time`、`retry_id` 与 `timestamp`）；lifecycle 状态更新由 `LifecycleObserver` 响应事件完成 |
| `get_repr(task) -> str` | 用 `format_repr(task, self.max_info)` 生成可读字符串 |
| `_find_lifecycle_db_path() -> Path | None` | 通过 `observers.find(LifecycleObserver)` 递归查找并返回其 `db_path`；未找到时为 `None` |

## 关键数据流

```mermaid
flowchart LR
    subgraph "BaseTaskNode"
        PutTask[put_task] -->|envelope| TaskQueue[TaskInQueue]
        PutSignal[put_signal] -->|signal| TaskQueue
        TaskQueue --> Dispatch[TaskDispatch]
        Dispatch -->|serial / thread / async| Worker[worker / async_worker]
        Worker -->|on start| OTS[on_task_start]
        Worker -->|on success| PTS[on_task_success]
        Worker -->|on fail| HTF[on_task_fail]
        Worker -->|on skip| HTS[on_task_skip]
        Worker -->|on retry| LTR[on_task_retry]
        PTS --> YieldQueue[TaskOutQueue]
        YieldQueue --> Downstream[(下游节点)]
        PTS -->|TaskSuccessEvent| Hub[ObserverHub]
        OTS -->|TaskStartEvent| Hub
        HTF -->|TaskFailEvent| Hub
        HTS -->|TaskSkipEvent| Hub
        LTR -->|TaskRetryEvent| Hub
    end

    PutTask --> CT[ctree_client]
    HTF --> CT
    PTS --> CT

    Hub --> Metrics[MetricsObserver]
    Hub --> Lifecycle[LifecycleObserver]
    Hub --> Log[LogObserver]
    Lifecycle --> SQLite[(sqlite 持久化)]
    Log --> LogStore[(日志文件)]
```

`ObserverHub` 是节点事件广播的出口端：节点在事件发生时统一调用 `self.observers.on_event(SomeEvent(...))`，已注册的 `MetricsObserver` / `LifecycleObserver` / `LogObserver` 等分别据此更新计数、写库、写日志。这些观察者由 `run_local_resources`（独立运行）或图级客户端装配注入；图调度时节点 hub 中会嵌套图级 hub，因此 `observers.find(...)` 可以穿透查找。

## 使用示例

> `BaseTaskNode` 不直接对外使用，下面的示例展示如何继承它编写自定义节点；实际生产中更推荐继承 `TaskExecutor`。

```python
import time

from celestialflow.node.core_node import BaseTaskNode
from celestialflow.runtime import TaskEnvelope
from celestialflow.runtime.util_types import CTreeEvent
from celestialflow.observer import TaskSuccessEvent, TaskInputEvent


class SquareNode(BaseTaskNode[int, int, int]):
    """把整数平方的最小节点示例。"""

    def on_task_success(self, task_envelope, result, start_perf):
        task = task_envelope.get_task()
        task_id = task_envelope.get_id()

        result_id = self.ctree_client.emit(CTreeEvent.TASK_SUCCESS, parents=[task_id])
        self.observers.on_event(
            TaskSuccessEvent(
                node=self.get_name(),
                task=task,
                task_repr=self.get_repr(task),
                result=result,
                result_repr=self.get_repr(result),
                elapsed=time.perf_counter() - start_perf,
                task_id=task_id,
                success_id=result_id,
                timestamp=time.time(),
            )
        )

        for target in self.yield_queue.get_target_names():
            downstream_id = self.ctree_client.emit(
                CTreeEvent.TASK_INPUT, parents=[result_id]
            )
            self.observers.on_event(
                TaskInputEvent(
                    node=target,
                    task=result,
                    task_repr=self.get_repr(result),
                    input_id=downstream_id,
                    parent_ids=(result_id,),
                    from_node=self.get_name(),
                    timestamp=time.time(),
                )
            )
            self.yield_queue.put_target(
                target, TaskEnvelope(task=result, id=downstream_id)
            )


node = SquareNode("Square", lambda x: x * x, execution_mode="serial")
node.run([1, 2, 3, 4])
```

## 异常一览

| 异常 | 触发场景 |
|------|---------|
| `ConfigurationError` | `_set_func` / `set_skip_func` / `set_delay_func` 中参数数量 ≠ 1；`set_execution_mode("async")` 但 `func` 非协程；`log_level` 不是字符串；`interval` 非正数（由 `TickClock` 校验） |
| `InvalidOptionError` | `execution_mode` 不在 `("serial", "thread", "async")`；`start()` 时模式既非 serial 也非 thread；`run` / `run_async` / `restore_db` 的 `log_level` 不在允许的级别集合中 |
| `CallableParameterKindError` | 回调存在非 `POSITIONAL_ONLY` / `POSITIONAL_OR_KEYWORD` 参数 |
| `NotImplementedError` | 子类未覆写 `on_task_success` |
| `ExceptionGroup` | `run` / `run_async` / `start` / `start_async` 过程中任何异常最终聚合抛出 |

## 注意事项

1. **一次性 `start`**：`start()` / `start_async()` 为一次性调用，**不保证**运行完毕后实例可被安全重置复用；如需重复执行请新建节点。
2. **setter 调用时机**：所有 setter 必须在 `start` 前完成，运行期间不要替换 `func`。
3. **运行期资源由装配入口托管**：`MetricsObserver` / `LifecycleObserver` / `LogObserver` 由 `run_local_resources`（独立运行）或图级客户端装配，`BaseTaskNode` 自身不直接持有 spout / inlet；`get_success_pairs()` / `get_error_pairs()` 在图级调度下同样可用。
4. **ctree 客户端**：默认 `LocalEventClient()` 在内部自增事件 ID，可随时通过 `set_ctree(...)` 替换为接入 `celestialtree` 的客户端。
5. **节拍资源**：节点持有独立的 `tickers` hub；`run` / `run_async` 会用 `interval` 驱动它，参与图调度时图级装配会把该 hub 收纳进图级 hub，由图级时钟统一驱动。
6. **指标与状态查询**：节点层不携带 `TaskMetrics`，计数统计统一由 `MetricsObserver` 依据事件维护；可通过 `get_metrics()` 或运行期状态 `MetricsView.get_node_metrics()` 读取。