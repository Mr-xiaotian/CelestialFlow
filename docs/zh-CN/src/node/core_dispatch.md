# src/celestialflow/node/core_dispatch.py

> 📅 最后更新日期: 2026/12/18

`core_dispatch.py` 定义了 `TaskDispatch[T, R, Y]`，即 `BaseTaskNode` 持有的"任务调度器"组件。它从节点对象的输入队列中拉取 `TaskEnvelope` / 终止信号，按 `execution_mode` 串行 / 线程 / 异步地调用节点回调，并负责合并终止信号、初始化 / 释放线程池，以及把 worker 最外层捕获到的异常交回宿主 `on_task_fail` 统一处理。

> `TaskDispatch` 是 `BaseTaskNode` 的**内部组件**，由 `BaseTaskNode.__init__` 在构造时自动创建；它不是公共 API，不出现在 `node/__init__.py` 的 `__all__` 中。

## 核心对象

### `TaskDispatch[T, R, Y]`

```python
class TaskDispatch[T, R, Y]:
    def __init__(
        self,
        task_node: BaseTaskNode[T, R, Y],
        func: Callable[[T], R] | Callable[[T], Awaitable[R]],
        max_workers: int,
    ): ...
```

| 字段 | 类型 | 说明 |
|------|------|------|
| `_task_node` | `BaseTaskNode[T, R, Y]` | 宿主节点（**不是** `TaskExecutor`，而是基类） |
| `_func` | `Callable[[T], R] | Callable[[T], Awaitable[R]]` | 节点回调引用 |
| `_max_workers` | `int` | 并发上限 |
| `_pool` | `ThreadPoolExecutor | None` | 线程池（仅 thread 模式使用） |

> 调度器会通过宿主对象反向调用 `_task_node.observers` / `_task_node.on_task_start` / `_task_node.on_task_success` / `_task_node.on_task_fail` / `_task_node.on_task_skip` / `_task_node.on_task_retry` / `_task_node.get_name` / `_task_node.ctree_client.emit` / `_task_node.task_queue` / `_task_node.yield_queue` 等。

## 公开调度方法

| 方法 | 用途 |
|------|------|
| `dispatch_serial()` | 在当前线程同步消费任务队列；遇到 `TerminationIdPool` 时合并并退出 |
| `dispatch_thread()` | 用 `ThreadPoolExecutor` 并发消费；任务数 ≥ `max_workers` 时阻塞等待空闲槽位 |
| `async dispatch_async()` | 维护 `pending` 任务集合限制并发的异步消费；流式到达、边收边跑 |

### `dispatch_serial`

主循环伪代码：

```text
while True:
    envelope = task_queue.get()
    if isinstance(envelope, TerminationIdPool):
        termination_signal = _process_termination_signal(envelope)
        break
    _worker(envelope)
yield_queue.put(termination_signal)
```

### `dispatch_thread`

```text
_init_pool("thread")
try:
    pending = set[Future[None]]()
    while True:
        envelope = task_queue.get()
        if isinstance(envelope, TerminationIdPool):
            termination_signal = _process_termination_signal(envelope)
            break
        # 限流：pending 数 ≥ max_workers 时阻塞等待已完成 futures
        while len(pending) >= max_workers:
            _, pending = wait(pending, return_when=FIRST_COMPLETED)
        pending.add(_pool.submit(_worker, envelope))
    wait(pending)  # 等待当前批次全部完成
    yield_queue.put(termination_signal)
finally:
    _release_pool()
```

### `dispatch_async`

```text
pending = set[asyncio.Task[None]]()

while True:
    envelope = await asyncio.to_thread(task_queue.get)  # 不阻塞事件循环
    if isinstance(envelope, TerminationIdPool):
        termination_signal = _process_termination_signal(envelope)
        break

    # 限流：pending 数 ≥ max_workers 时等待最早完成的任务
    while len(pending) >= max_workers:
        _, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)

    task = asyncio.create_task(self._async_worker(envelope))
    pending.add(task)

if pending:
    await asyncio.gather(*pending)  # 等待队列耗尽后仍在执行的批次
yield_queue.put(termination_signal)
```

> 异步路径**不使用 `asyncio.Semaphore`**：并发上限完全由 `pending` 集合的 `len` 控制。每轮循环在创建新 task 前先检查 `len(pending) >= self.max_workers`，用 `asyncio.wait(..., return_when=asyncio.FIRST_COMPLETED)` 等出空位；收到终止信号后不再收新任务，但会 `asyncio.gather` 等待所有在途任务完成，再向下游投递合并后的终止信号。

## 内部辅助方法

| 方法 | 行为 |
|------|------|
| `_call_sync(task) -> R` | 调用同步回调；若返回 awaitable，抛 `ConfigurationError` |
| `_call_async(task) -> R` | 调用异步回调；若返回值不可 await，抛 `ConfigurationError` |
| `_worker(envelope) -> None` | 同步执行单个任务：先判断 `skip_func`（命中则调用 `on_task_skip` 并返回），再调用 `on_task_start` 广播开始事件，然后进入 `for fail_times in range(1, max_retries + 2)` 重试循环；命中 `retry_exceptions` 时按 `delay_func(fail_times)` 计算等待秒数（无 `delay_func` 则为 0），调用 `on_task_retry(task_envelope, exception, fail_times, delay_time)` 并 `time.sleep(delay_time)`；达到重试上限或非可重试异常时调用 `on_task_fail`；成功时调用 `on_task_success`。最外层 `try` 捕获到未处理异常时同样调用 `task_node.on_task_fail(task_envelope, exception)` 兜底 |
| `_async_worker(envelope) -> None` | 异步版 `_worker`，使用 `await self._call_async(task)`，重试等待使用 `await asyncio.sleep(delay_time)`；最外层异常同样交给 `on_task_fail` 兜底 |
| `_process_termination_signal(pool) -> TerminationSignal` | 把 `TerminationIdPool.ids` 中的所有 id 通过 `ctree_client.emit(CTreeEvent.TERMINATION_MERGE, parents=...)` 合并为单个 `TerminationSignal(source=task_node.get_name())`，并通过 `task_node.observers.on_event(TerminationMergeEvent(..., timestamp=time.time()))` 广播 |
| `_init_pool(execution_mode)` | 仅当 `execution_mode == "thread"` 且 `_pool is None` 时构造 `ThreadPoolExecutor(max_workers=self.max_workers)` |
| `_release_pool()` | 关闭并清空 `_pool`（线程模式结束时调用） |

### 重试次数语义

`_worker` / `_async_worker` 都从宿主读取 `task_node.max_retries`（构造时已被 `max(max_retries, 0)` 夹取，因此恒 `>= 0`）：

- `max_retries = 0`：`range(1, max_retries + 2)` 只产生一次迭代，即**不重试**；
- `max_retries = n`：最多执行 `n + 1` 次（原始一次 + `n` 次重试）。

是否重试还取决于异常是否命中 `task_node.retry_exceptions`；未命中则立即走 `on_task_fail`。

### `_worker` 重试循环细节

```python
def _worker(self, task_envelope: TaskEnvelope[T]) -> None:
    try:
        task = task_envelope.get_task()
        if self._task_node.skip_func is not None and self._task_node.skip_func(task):
            self._task_node.on_task_skip(task_envelope)
            return

        self._task_node.on_task_start(task_envelope)
        max_retries = self._task_node.max_retries
        for fail_times in range(1, max_retries + 2):
            try:
                start_perf = time.perf_counter()
                result = self._call_sync(task)
                self._task_node.on_task_success(task_envelope, result, start_perf)
                return
            except Exception as exception:
                if fail_times > max_retries or not isinstance(
                    exception, self._task_node.retry_exceptions
                ):
                    self._task_node.on_task_fail(task_envelope, exception)
                    return
                delay_time = 0.0
                if self._task_node.delay_func is not None:
                    delay_time = self._task_node.delay_func(fail_times)
                self._task_node.on_task_retry(
                    task_envelope, exception, fail_times, delay_time
                )
                if delay_time > 0:
                    time.sleep(delay_time)
    except Exception as exception:
        self._task_node.on_task_fail(task_envelope, exception)
```

## 关键数据流

```mermaid
sequenceDiagram
    participant Q as TaskInQueue
    participant D as TaskDispatch
    participant W as _worker / _async_worker
    participant N as BaseTaskNode
    participant R as TaskOutQueue

    loop 消费任务
        D->>Q: get()
        alt 终止信号池
            D->>N: _process_termination_signal(pool)
            D->>R: put(termination_signal)
            Note over D: 退出循环
        else 普通信封
            D->>W: _worker(envelope)
            W->>N: on_task_start / on_task_success / on_task_fail / on_task_skip / on_task_retry
            N->>N: observers 广播对应事件
        end
    end
```

## 异常一览

| 异常 | 触发场景 |
|------|---------|
| `ConfigurationError` | 同步调用返回 awaitable / 异步调用返回非 awaitable |
| `InitializationError` | `dispatch_thread` 中 `_pool is None`（理论上 `_init_pool` 已保证，但代码保留兜底） |

> worker 最外层捕获到的其他异常不会重新抛出到框架调度路径，而是通过 `task_node.on_task_fail(task_envelope, exception)` 计入该任务的失败记录（触发 `TaskFailEvent` 并持久化 `error_type` / `error_message`）。

## 与宿主 `BaseTaskNode` 的关系

```mermaid
classDiagram
    class BaseTaskNode {
        +TaskDispatch _dispatch
        +TaskInQueue task_queue
        +TaskOutQueue yield_queue
        +ObserverHub observers
        +EventClient ctree_client
    }
    class TaskDispatch {
        +BaseTaskNode _task_node
        +Callable _func
        +int _max_workers
        +dispatch_serial()
        +dispatch_thread()
        +dispatch_async()
    }

    BaseTaskNode "1" *-- "1" TaskDispatch : 构造时创建
    TaskDispatch ..> BaseTaskNode : 反向调用 on_task_success 等
```

> 在 `BaseTaskNode.__init__` 中通过 `self._dispatch = TaskDispatch(cast(BaseTaskNode[T, R, Y], self), self.func, self.max_workers)` 完成宿主绑定。

## 注意事项

1. **宿主类型是 `BaseTaskNode` 而非 `TaskExecutor`**：即使实际传入的是 `TaskSplitter` / `TaskRouter`，调度器也只通过 `BaseTaskNode` 接口访问宿主。
2. **终止信号路径**：单条 `TerminationSignal` 在 `TaskInQueue` 中会与其他来源合并为 `TerminationIdPool`；调度器在收到池子时统一 emit `TERMINATION_MERGE`，并通过 `observers.on_event(TerminationMergeEvent(...))` 广播。
3. **线程池生命周期**：`_pool` 仅在 `dispatch_thread` 中临时存在，进入前 `_init_pool`、退出时 `_release_pool`，因此同一调度器不支持跨次 `start` 复用。
4. **异步路径不阻塞事件循环**：`dispatch_async` 用 `asyncio.to_thread(task_queue.get)` 拉取输入，并通过 `pending` 集合的 `len` 与 `asyncio.wait(FIRST_COMPLETED)` 控制并发，实现"边收边跑"且不卡事件循环；不使用 `asyncio.Semaphore`。
5. **worker 兜底异常回到宿主**：`_worker` / `_async_worker` 最外层 `except Exception` 调用 `task_node.on_task_fail(task_envelope, exception)`，由宿主统一广播失败事件并持久化错误，调度器自身不额外广播崩溃事件。
6. **支持跳过判定**：`_worker` / `_async_worker` 在执行前先判断 `skip_func`，命中则调用 `on_task_skip` 并直接返回；未被跳过的任务会先调用 `on_task_start` 广播一次开始事件。
7. **重试延迟**：重试前通过宿主的 `delay_func(fail_times)` 计算等待秒数（默认 0），并携带 `delay_time` 调用 `on_task_retry`；同步路径用 `time.sleep`、异步路径用 `asyncio.sleep` 等待。