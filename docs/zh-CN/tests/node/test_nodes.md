# tests/node/test_nodes.py

> 📅 最后更新日期: 2026/12/18

## 作用

验证 `celestialflow.node.core_nodes` 中三个具体节点类 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 的执行、拆分、路由与跳过行为，覆盖串行 / 线程 / 异步三种执行模式、从 sqlite 持久化回放、节点初始化约束、`skip_func` 语义、路由未知目标报错以及绑定在多模式下保持稳定；同时验证节点脱离任务图独立运行时，由节点本地时钟驱动自身 ticker hub。

## 核心测试对象

| 类 / 函数 | 角色 | 说明 |
|-----------|------|------|
| `TaskExecutor` | 被测类 | 通用执行器，验证 `serial` / `thread` / `async`、异常处理、retry、restore_db、结果持久化、扇出载荷语义 |
| `TaskSplitter` | 被测类 | 1→N 拆分器，验证 `downstream_counts`、空可迭代、生成器、自定义拆分函数 |
| `TaskRouter` | 被测类 | 路由器，`func` 返回 `dict[str, Y]` 映射；验证 `downstream_counts`、未知 target 失败提示、按目标分发、绑定跨模式稳定 |
| `TaskSkip`（`skip_func` / `on_task_skip`） | 被测行为 | 跳过判定不调用任务函数、只计 `skipped`、不消耗重试，并可被覆写；`task.skip` 事件与 `skipped` 生命周期记录的完整链路 |
| `_insert_records` / `connect_db` / `insert_record` | 工具 | 用 `connect_db` 建连后逐条 `insert_record` 写入失败 / pending 记录（重复 `input_event_id` 跳过），用于回放测试 |
| `load_task_error_records` / `load_task_result_records` | 工具 | 读取 sqlite 中的 task-error / task-result 对，用于断言生命周期持久化结果 |
| `lifecycle_db_of` | 工具（`conftest`） | 从节点或任务图的 hub 中查找 `LifecycleObserver` 并返回其 `db_path`，供直接查询 sqlite |
| `build_result_dict` | 工具 | 聚合 `get_success_pairs` 与 `get_error_pairs` 为 `{task: result_or_error_str}` |
| `_counts` | 工具 | 经 `metrics_of(node).get_node_metrics(name)` 取出 `NodeMetrics`，并映射为 `tasks_input` / `tasks_succeeded` / `tasks_failed` / `tasks_skipped` / `tasks_processed` / `tasks_pending` 六个键的字典 |
| `_patch_fast_clock` | 工具（`monkeypatch`） | 把 `core_run` 模块中的 `TickClock` 替换为固定 0.01 秒基准周期的工厂，便于短任务内观察到多次节拍 |
| `_RecordingTicker` | 测试用 `Ticker` 子类 | 在 `on_tick(event)` 中记录 `event.seq`，用于断言节拍确实被触发 |
| `TestNodeTickers` | 用例类 | 覆盖节点独立运行时的 ticker hub 与本地时钟装配 |

## 关键测试场景

### `TestTaskExecutor` — 执行器（17 用例）

| 用例 | 覆盖目标 |
|------|---------|
| `test_serial_basic` | 串行执行 5 个任务，succeeded=5、failed=0、pending=0 |
| `test_serial_with_errors` | 串行执行 `[1,-1,2,-2,3]`，`PersistedError.error_type == "ValueError"`，succeeded=3 / failed=2 |
| `test_serial_retry` | 注册 `RuntimeError` 为可重试；前 2 次抛错后第 3 次返回 `x+100`，`call_count == 3` |
| `test_serial_no_retry_for_unmatched_exception` | 未注册的异常不会触发重试，直接 failed |
| `test_thread_basic` | 线程模式（4 worker）成功处理 5 任务 |
| `test_async_basic` | 异步模式成功处理 3 任务 |
| `test_async_double` | 异步模式连续处理 20 任务 |
| `test_restore_db` | 默认只读本节点 `node == self.get_name()` 的 failed / pending，回放 3 条成功 |
| `test_restore_db_filters_error_type_when_enabled` | `filter_by_error_type=True` + `set_retry_exceptions(RuntimeError)` 时只回放 RuntimeError |
| `test_restore_db_filter_keeps_pending_records` | 开启过滤时 `pending` 记录始终保留 |
| `test_success_persist` | 成功结果持久化后，`get_success_pairs()` 能读回 |
| `test_graph_run_node_reads_lifecycle_through_nested_hub` | 图运行时节点可通过嵌套 hub 找到图级 `LifecycleObserver` 并读回成功结果 |
| `test_rejects_zero_argument_func` | 0 参函数应抛 `ConfigurationError` |
| `test_rejects_multi_argument_func` | 多参函数应抛 `ConfigurationError` |
| `test_name_and_execution_mode` | `get_name()` 与 `execution_mode` 暴露正确 |
| `test_get_metrics_returns_view_after_run` | 运行前 `get_metrics() is None`；运行后返回指标视图，可按节点名读取 `NodeMetrics`（`succeeded == 2`） |
| `test_fanout_downstream_records_result_as_input` | 普通 executor 扇出时，下游记录的是上游的结果而非上游的输入 |

### `TestTaskSkip` — 跳过行为（9 用例）

| 用例 | 覆盖目标 |
|------|---------|
| `test_no_skip_func_executes_all_tasks` | 未配置 `skip_func` 时 `tasks_skipped == 0`、全部任务执行成功 |
| `test_serial_skip_matching_tasks` | 串行模式下偶数任务被跳过：`executed == [1, 3, 5]`，`skipped=2` / `succeeded=3` / `failed=0` / `pending=0` |
| `test_thread_skip` | 线程模式下 `skip_func` 同样生效（负数跳过 2 个、成功 3 个） |
| `test_async_skip` | 异步模式下 `skip_func` 同样生效（`0` 被跳过 1 个、成功 2 个） |
| `test_skip_does_not_consume_retries` | 被跳过的任务不调用 `func`（`call_count == 0`）、不触发重试与失败处理 |
| `test_set_skip_func_none_disables_skip` | `set_skip_func(None)` 清除判定后任务恢复正常执行，`skipped == 0` |
| `test_skip_func_signature_validation` | `skip_func` 参数个数不是 1（0 参 / 2 参）时，构造 `TaskExecutor` 抛 `ConfigurationError` |
| `test_skip_overridden_handler_receives_envelope` | 覆写 `on_task_skip` 可收到被跳过的 `TaskEnvelope`（`[-1, -2]`），`skipped == 2` |
| `test_skip_full_chain` | 跳过任务发布 `CTreeEvent.TASK_SKIP` 事件（2 次），并在 lifecycle 中留下 `["skipped", "success", "skipped"]` 状态序列 |

### `TestTaskSplitter` — 拆分器（5 用例）

| 用例 | 覆盖目标 |
|------|---------|
| `test_splitter_init` | 默认 `execution_mode="serial"`，尚未绑定下游 |
| `test_splitter_process_success` | `TaskGraph` 串联后下游 `succeeded == 3`、`downstream_counts["A"] == 3` |
| `test_splitter_allows_empty_iterable` | 空可迭代不抛异常，下游 succeeded=0、无发送计数 |
| `test_splitter_supports_generator_input` | 一次性生成器也能被完整拆分（发送计数=3） |
| `test_splitter_custom_func_transforms_items` | 自定义拆分函数对子任务做变换后再分发，下游结果 `["a", "b", "c"]` |

### `TestTaskRouter` — 路由器（6 用例）

| 用例 | 覆盖目标 |
|------|---------|
| `test_router_init` | 默认 `serial`，尚未绑定下游 |
| `test_router_func_returns_target_payload_map` | `func(task)` 返回 `{target: payload}` 映射 |
| `test_router_process_success` | `TaskGraph` 中两个下游 `target1` / `target2` 各收 1 条，`downstream_counts` 各自 = 1 |
| `test_router_unknown_target_fails_with_hint` | 已连接目标正常送达；未连接目标计入 failed，错误信息含 `Unknown target: ghost` 与允许目标列表 |
| `test_router_dispatch_targets_receive_own_payload` | 一次路由返回多个目标时，各下游收到各自的载荷而非路由器输入 |
| `test_router_binding_survives_mode_switch` | `connect_to` 建立的绑定切换 `execution_mode` 后仍稳定 |

### `TestNodeTickers` — 独立运行时的节拍驱动（1 用例）

| 用例 | 覆盖目标 |
|------|---------|
| `test_node_ticker_ticks_when_run_standalone` | 节点不经过任务图、直接 `node.run([1])` 时，`run_local_resources` 装配的本地 `TickClock` 应驱动节点的 `TickHub`，使注册的 `_RecordingTicker` 至少触发一次（`ticker.seqs` 非空）；同时 `node.get_tickers().find(_RecordingTicker)` 仍返回该注册实例 |

```mermaid
flowchart LR
    Run[node.run] --> Res[run_local_resources]
    Res --> Clock[TickClock 0.01s<br/>由 monkeypatch 注入]
    Clock --> Hub[节点 tickers: TickHub]
    Hub --> T[_RecordingTicker.on_tick]
    T --> Seq[记录 event.seq]
```

> 基准周期通过 `monkeypatch.setattr(core_run, "TickClock", ...)` 替换，只影响 `run_local_resources` 内部的时钟构造；`_RecordingTicker` 未覆写 `tick_period`，默认值为 1，因此每拍都会触发并记录 `event.seq`。

## 关键数据流

```mermaid
flowchart LR
    subgraph "TaskExecutor"
        PutTask[put_task] -->|envelope| Q[task_queue]
        Q --> D[Dispatch]
        D --> W[worker]
        W -->|success| SP[on_task_success]
        SP --> Counter[(metrics 计数)]
        SP --> Downstream[(下游节点 yield_queue)]
    end

    subgraph "TaskSplitter"
        Q2[task_queue] --> DS[拆分函数]
        DS --> PSR[on_task_success]
        PSR -->|每个子任务| PSR_put[yield_queue.put_target]
        PSR_put --> SC[(downstream_counts)]
        PSR_put --> Down2[(下游节点 per item)]
    end

    subgraph "TaskRouter"
        Q3[task_queue] --> DR[路由函数]
        DR -->|dict target:payload| PR[on_task_success]
        PR --> RC[(downstream_counts)]
        PR --> Down3[(指定下游节点)]
    end

    subgraph "TaskSkip"
        Q4[task_queue] --> Skip{skip_func 命中?}
        Skip -- 是 --> HTS[on_task_skip]
        HTS --> SK[(skipped 计数 + task.skip 事件)]
        HTS --> SkDB[(lifecycle: skipped)]
        Skip -- 否 --> Exec[正常执行]
    end
```

> 指标计数经 `metrics_of(graph).get_node_metrics(name).downstream_counts` 读取；`downstream_counts` 为节点间实际发送次数的映射（未发送的边不出现）。

## 测试覆盖矩阵

| 测试类 | 用例数 | 覆盖目标 |
|--------|--------|---------|
| `TestTaskExecutor` | 17 | 三种执行模式、retry 命中/不命中、sqlite 回放（含按 error_type 过滤）、持久化、嵌套 hub 查找、`get_metrics()` 视图、回调签名校验、扇出载荷语义 |
| `TestTaskSkip` | 9 | 默认不跳过、串行/线程/异步跳过、跳过不消耗重试、`set_skip_func(None)`、签名校验、覆写 `on_task_skip`、`task.skip` 事件与 lifecycle 记录 |
| `TestTaskSplitter` | 5 | 默认参数、图集成、空可迭代、生成器、自定义拆分函数 |
| `TestTaskRouter` | 6 | 默认参数、`func` 返回映射、图集成、未知 target 报错、按载荷分发、绑定跨模式稳定 |
| `TestNodeTickers` | 1 | 节点独立运行时由本地时钟驱动自身 ticker hub |
| **合计** | **38** | |

## 运行方式

```bash
# 全部执行
pytest tests/node/test_nodes.py -v

# 仅运行 TaskExecutor 测试
pytest tests/node/test_nodes.py -k "TestTaskExecutor" -v

# 仅运行跳过行为测试
pytest tests/node/test_nodes.py -k "TaskSkip" -v

# 仅运行 TaskSplitter 测试
pytest tests/node/test_nodes.py -k "TaskSplitter" -v

# 仅运行 TaskRouter 测试
pytest tests/node/test_nodes.py -k "TestTaskRouter" -v

# 仅运行 sqlite 回放用例
pytest tests/node/test_nodes.py -k "restore_db" -v

# 仅运行节点 ticker 用例
pytest tests/node/test_nodes.py -k "NodeTickers" -v
```

## 性能参考

| 测试类 | 耗时 |
|--------|------|
| `TestTaskExecutor` | < 2.0s（含 sqlite 持久化与回放） |
| `TestTaskSkip` | < 1.0s（含 lifecycle sqlite 写入） |
| `TestTaskSplitter` | < 1.0s |
| `TestTaskRouter` | < 1.0s |
| `TestNodeTickers` | < 0.5s（任务函数 `sleep(0.1)` 保证运行期覆盖至少一次 0.01s 节拍） |

## 注意事项

- `test_restore_db*` 用例通过本文件的 `_insert_records` 辅助函数写入 sqlite：它先用 `connect_db` 建立连接，再逐条调用 `insert_record`（重复 `input_event_id` 触发 `sqlite3.IntegrityError` 时跳过），最后统一 `commit()` 并关闭连接；记录字段 `node` 为节点名称。
- `test_graph_run_node_reads_lifecycle_through_nested_hub` 验证图运行时 `ObserverHub` 的嵌套注入：图级 `LifecycleObserver` 经 `graph.add_observer(...)` 注册后，节点可通过 `observers.find(LifecycleObserver)` 递归找到它，从而读回成功结果。
- `test_skip_full_chain` 通过 `executor.set_ctree(ctree)` 注入最小事件客户端，断言 `CTreeEvent.TASK_SKIP` 出现 2 次，并直接查询 `status` 表确认状态序列为 `skipped / success / skipped`。
- `test_router_unknown_target_fails_with_hint` 通过 `load_task_error_records` 与 `get_node_metrics(...).failed / processed` 断言未知目标失败，错误 message 含 `Unknown target: <name>` 与允许目标列表，而非在 router 层抛出异常。
- `test_router_binding_survives_mode_switch` 与 `test_connect_to_binding_survives_execution_mode_switch`（见 test_node.md）均为回归测试，覆盖绑定在多模式下保持稳定的语义。
- `test_node_ticker_ticks_when_run_standalone` 在 `node.run(...)` 期间依赖 `run_local_resources` 创建并启动 `TickClock`，退出时按 `clock → tickers → observers` 的逆序回收；用例以 `time.sleep(0.1)` 的短任务制造足够运行窗口，并在运行结束后断言节点 `TickHub.find(...)` 仍能取回先前注册的 ticker。
- 异步用例需 `pytest-asyncio` 插件（项目已配置 `pytest.mark.asyncio`）。
- 相关实现位于 `src/celestialflow/node/core_nodes.py`（`TaskExecutor` / `TaskSplitter` / `TaskRouter`）、`src/celestialflow/node/core_node.py`（`skip_func` 与 `on_task_skip`）、`src/celestialflow/node/core_dispatch.py`（调度循环中的跳过判定）与 `src/celestialflow/persist/util_sqlite.py`（回放读取辅助函数）。
- 节点任务处理钩子已统一命名为 `on_task_start` / `on_task_success` / `on_task_fail` / `on_task_skip` / `on_task_retry`；其中 `on_task_skip` 可由 `TaskExecutor` 子类覆写。
- `test_get_metrics_returns_view_after_run` 验证 `get_metrics()` 在未运行时返回 `None`，运行后返回可查询 `NodeMetrics` 的只读指标视图。