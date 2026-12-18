# tests/node/test_dispatch.py

> 📅 最后更新日期: 2026/12/18

## 作用

验证 `celestialflow.node.core_dispatch.TaskDispatch` 在 `serial` / `thread` / `async` 三种调度模式下的核心行为：任务正常执行、异常重试（成功 / 耗尽）、重试延迟函数 `delay_func`、任务开始事件 `TaskStartEvent`、终止信号合并退出，以及失败 / 重试处理链自身崩溃时由 observer hub 隔离并照常发出终止信号的兜底逻辑。

## 核心测试对象

| 类 / 函数 | 角色 | 说明 |
|-----------|------|------|
| `TaskDispatch` | 被测类 | 任务调度器，从 `task_queue` 拉取 `TaskEnvelope` / 终止池（`TerminationIdPool`，测试以 `TerminationSignal` 注入后由队列转换），按模式执行后把合并后的终止信号写回 `yield_queue` |
| `TaskExecutor` | 宿主 | 构造最小可运行的执行器用作调度宿主 |
| `_CtreeStub` / `_SequentialCtreeStub` | Mock | 替换 `ctree_client.emit` 为递增整数，避免与 sqlite 唯一约束冲突 |
| `MetricsObserver` | 指标观察者 | 由 `_make_executor` 经 `e.observers.add_observer(...)` 注册，指标随事件更新；测试经 `metrics_of(executor)` 读取 |
| `_CrashOnFailObserver` | 模拟 Observer | 在 `on_event` 收到 `TaskFailEvent` 时抛异常，验证 observer hub 的异常隔离 |
| `_CrashOnRetryObserver` | 模拟 Observer | 在 `on_event` 收到 `TaskRetryEvent` 时抛异常，验证重试处理链崩溃兜底 |
| `_StartRecorder` / `_assert_start_events` | 测试辅助 | 记录 `TaskStartEvent`，并断言每个任务恰好产生一条开始事件（`task` 覆盖 0–3、`node == "test"`） |
| `_RetryTwiceThenSucceed` / `_AsyncRetryTwiceThenSucceed` | 测试回调 | 前 2 次抛 `ValueError`、第 3 次返回 `x * x` 的同步 / 异步重试函数对象 |
| `_make_executor` / `_put` / `_put_termination` / `_collect_results` / `_run_dispatch` | 工具函数 | 构造执行器、注入任务 / 终止信号、收集结果、按模式运行调度器 |

`_make_executor` 关键构成：
- `TaskExecutor(name, func, max_retries=...)` + `set_retry_exceptions(ValueError)`
- `e.ctree_client = _CtreeStub()`
- 注册单节点 `MetricsObserver`（模拟 `node.run` 路径）
- 通过公开 API `e.yield_queue.add_queue("test_collector", collector)` 注册结果收集队列，结果由 `_RESULT_COLLECTORS[e]` 弱引用映射回溯

## 关键测试场景

### `TestDispatchSerial` — 串行调度

| 用例 | 覆盖目标 |
|------|---------|
| `test_single_task` | 串行模式处理单个任务，`get_task() == 9` |
| `test_multiple_tasks` | 串行模式处理 5 个任务，结果数量 + 终止信号 = 6 |
| `test_retry_then_succeed` | 前 2 次抛 `ValueError`、第 3 次成功；最终 `func.calls == 3` |
| `test_retry_exhausted` | 持续抛错时仅输出终止信号 |
| `test_termination_single_id` | 单个终止 ID 能正确传递到结果队列 |
| `test_termination_multi_id` | 多个终止 ID 合并后只输出 1 个终止信号 |
| `test_success_fanout_creates_distinct_downstream_ids` | 成功扇出时为每个真实下游生成独立 `TaskEnvelope.get_id()`；用例注册并启动 `LifecycleObserver`，经其内部 `LifecycleInlet` / `LifecycleSpout` 持久化后，`get_success_pairs()` 能读回结果 |

### `TestDispatchThread` — 线程调度

| 用例 | 覆盖目标 |
|------|---------|
| `test_basic_parallel` | 10 任务、4 线程并行处理，结果数 = 10 |

### `TestDispatchAsync` — 异步调度

| 用例 | 覆盖目标 |
|------|---------|
| `test_basic_async` | 10 任务、`max_workers=4` 的协程并发，结果数 = 10 |
| `test_async_retry_then_succeed` | 异步重试：前 2 次抛错、第 3 次成功，`func.calls == 3` |

### `TestHandlerCrashKeepsTerminationSignal` — 处理链崩溃兜底（参数化覆盖三种模式）

| 用例 | 覆盖目标 |
|------|---------|
| `test_fail_handler_crash_keeps_termination` | `_CrashOnFailObserver` 在 `on_event(TaskFailEvent)` 中抛 `RuntimeError`，异常被 observer hub 隔离（不逃逸到调度路径）；`max_retries=0` 表示不重试，任务只执行一次；`observer.calls == 1`，`handle_task_fail` 照常完成失败记账（`failed == 1`），结果队列仅剩终止信号 |
| `test_retry_handler_crash_keeps_termination` | `_CrashOnRetryObserver` 在 `on_event(TaskRetryEvent)` 中抛异常时同样被 hub 隔离；`max_retries=1` 时调度继续直到重试耗尽，`observer.calls == 1`，最终计入一次失败且终止信号照常发出 |

### `TestRetryDelay` — 重试延迟函数（参数化覆盖三种模式）

| 用例 | 覆盖目标 |
|------|---------|
| `test_delay_func_receives_fail_times_and_sleeps` | 通过 `set_delay_func(delay_func)` 配置延迟函数；`delay_func(fail_times)` 按失败次数依次收到 `[1, 2]` 并返回对应秒数；三种模式下均断言 `func.calls == 3`、`calls == [1, 2]`、延迟等待序列 `sleeps == [1.0, 2.0]`（同步 / 线程模式 monkeypatch `time.sleep`，异步模式 monkeypatch `asyncio.sleep`） |

### `TestTaskStartEvent` — 任务开始事件（参数化覆盖三种模式）

| 用例 | 覆盖目标 |
|------|---------|
| `test_task_start_emitted_once_per_task` | 4 个任务在三种调度模式下均恰好发出 4 条 `TaskStartEvent`：事件 `task` 集合等于 `{0, 1, 2, 3}`、`node == "test"`，且每个任务仅发出一次 |

### `TestDispatchCoreBehavior` — 跨模式参数化

| 用例 | 覆盖目标 |
|------|---------|
| `test_empty_queue_with_termination` | 空队列 + 终止信号时三种模式都能正常退出 |
| `test_result_count` | 5 任务在三种模式下结果数都为 5（不含终止信号） |

## 关键数据流

```mermaid
flowchart LR
    In[task_queue.get] --> Sig{is TerminationIdPool?}
    Sig -- yes --> Merge[_process_termination_signal 合并终止 ID]
    Merge --> Break[break 循环]
    Sig -- no --> Cap{pending >= max_workers?}
    Cap -- yes --> Wait[wait / await FIRST_COMPLETED]
    Wait --> Cap
    Cap -- no --> Worker[_worker / _async_worker]
    Worker --> Pending[pending 集合]
    Pending --> Cap
    Break --> Drain[等待 pending 全部完成]
    Drain --> Put[yield_queue.put signal]
```

> `serial` 直接逐个 `_worker` 执行；`thread` / `async` 用 `pending` 集合记录在飞任务，并在 `len(pending) >= max_workers` 时先等待至少一个完成，从而让并发上限严格受 `max_workers` 约束，同时支持流式到达的任务。

## 测试覆盖矩阵

| 测试类 | 用例数 | 覆盖目标 |
|--------|--------|---------|
| `TestDispatchSerial` | 7 | 单/多任务、重试成功、重试耗尽、单/多 ID 终止信号、成功扇出独立下游 ID |
| `TestDispatchThread` | 1 | 10 任务并发 |
| `TestDispatchAsync` | 2 | 10 任务 `pending` 上限内并发、异步重试成功 |
| `TestHandlerCrashKeepsTerminationSignal` | 2 | 失败处理链崩溃、重试处理链崩溃（参数化 3 种模式 → 6 用例） |
| `TestRetryDelay` | 1 | 重试延迟函数按失败次数调用并等待（参数化 3 种模式 → 3 用例） |
| `TestTaskStartEvent` | 1 | 每个任务恰好发出一次开始事件（参数化 3 种模式 → 3 用例） |
| `TestDispatchCoreBehavior` | 2 | 空队列退出、5 任务结果数（参数化 3 种模式 → 6 用例） |
| **合计** | **16**（参数化展开后 28） | |

## 运行方式

```bash
# 全部执行
pytest tests/node/test_dispatch.py -v

# 仅运行串行调度测试
pytest tests/node/test_dispatch.py -k "Serial" -v

# 仅运行线程调度测试
pytest tests/node/test_dispatch.py -k "Thread" -v

# 仅运行异步调度测试
pytest tests/node/test_dispatch.py -k "Async" -v

# 仅运行 handler 崩溃兜底测试
pytest tests/node/test_dispatch.py -k "Crash" -v

# 仅运行重试延迟函数测试
pytest tests/node/test_dispatch.py -k "RetryDelay" -v

# 仅运行任务开始事件测试
pytest tests/node/test_dispatch.py -k "TaskStartEvent" -v

# 仅运行跨模式参数化测试
pytest tests/node/test_dispatch.py -k "CoreBehavior" -v
```

## 性能参考

| 测试类 | 耗时 |
|--------|------|
| `TestDispatchSerial` | < 0.5s |
| `TestDispatchThread` | < 0.5s |
| `TestDispatchAsync` | < 0.5s |
| `TestHandlerCrashKeepsTerminationSignal` | < 1.0s（6 用例 = 2 场景 × 3 模式） |
| `TestRetryDelay` | < 0.5s（3 用例；延迟等待被 monkeypatch 替换，不产生真实等待） |
| `TestTaskStartEvent` | < 0.5s（3 用例） |
| `TestDispatchCoreBehavior` | < 1.0s（6 用例 = 2 场景 × 3 模式） |

## 注意事项

- 终止信号通过公开 API `executor.task_queue.put(TerminationSignal(_id=..., source="input"))` 注入，由调度器 `_process_termination_signal()` 合并后退出循环，不直接操作内部终止 ID 池。
- `_CtreeStub` 起始 ID 默认为 42，避免与 sqlite 唯一约束冲突；`test_success_fanout_creates_distinct_downstream_ids` 另用 `_SequentialCtreeStub`（起始 100）以区分每个下游的 ID。
- `test_success_fanout_creates_distinct_downstream_ids` 直接驱动 dispatch（不经 `node.run`），因此手动创建 `LifecycleObserver`、通过 `executor.add_observer(...)` 注册并 `start()`，模拟持久化回归；观察者内部自行绑定 `LifecycleInlet` / `LifecycleSpout`。
- 通过公开 API（`task_queue.put` / `yield_queue.add_queue`）注入测试夹具，避免修改 `executor` 内部状态；结果收集队列经弱引用字典回溯。
- 失败 / 重试 observer 抛出的异常在 observer hub 层被隔离（并转交该观察者自身的 `handle_exception`），因此 `handle_task_fail` 仍能正常完成失败记账并返回，调度循环继续消费到终止信号。
- 重试次数语义：`BaseTaskNode` 用 `max(max_retries, 0)` 夹取配置，调度循环按 `range(1, max_retries + 2)` 执行，因此 `max_retries=0` 表示不重试、最多执行 1 次；`max_retries=n` 最多执行 `n+1` 次。
- `thread` / `async` 调度都以 `pending` 集合限制在飞任务数量：达到 `max_workers` 时先等待至少一个完成再接收下一个，因此并发上限严格受 `max_workers` 约束，同时支持流式到达的任务。
- `TestHandlerCrashKeepsTerminationSignal` 的两个用例都断言 `observer.calls == 1`、结果队列仅剩终止信号，并断言最终 `metrics_of(executor).get_node_metrics(name).failed == 1`（重试耗尽后同样计入一次最终失败）。
- `TestRetryDelay` 验证重试循环在每次可重试失败后调用 `delay_func(fail_times)`，把 `delay_time` 传给 `on_task_retry`，并在 `delay_time > 0` 时进入等待（同步 / 异步分别使用 `time.sleep` / `asyncio.sleep`）。
- `TestTaskStartEvent` 验证调度器在跳过判定之后、进入执行 / 重试循环之前调用 `on_task_start`，因此每个真正执行的任务只发一次 `TaskStartEvent`（被跳过任务不发、重试不重复发）。
- 相关实现位于 `src/celestialflow/node/core_dispatch.py` 与 `src/celestialflow/node/core_node.py`。