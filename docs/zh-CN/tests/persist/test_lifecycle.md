# tests/persist/test_lifecycle.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证 `celestialflow.persist.core_lifecycle` 中 `LifecycleObserver` 的生命周期持久化能力：观察者把任务事件与终止事件翻译为 `LifecycleRecord`，经 `LifecycleInlet.send()` 投递到后台 `LifecycleSpout`，由 spout 同步写入 sqlite 的三张表——状态快照表 `status`、不可变事件账本 `events`、事件父边表 `event_parents`。测试同时覆盖错误 / 结果回读、重试次数、跳过与终止事件血缘。

## 核心测试对象

| 类 / 对象 | 来源 | 说明 |
|-----------|------|------|
| `LifecycleObserver` | `celestialflow.persist.core_lifecycle` | 观察者门面：内部创建并绑定 `LifecycleSpout` 与 `LifecycleInlet`，提供 `start()` / `stop()` / `db_path`，在 `on_event(event)` 中把事件翻译为生命周期记录 |
| `LifecycleRecord` | `celestialflow.persist.core_lifecycle` | 记录联合类型，成员为下列 7 个不可变 dataclass |
| `InsertRecord` | 同上 | `TaskInputEvent` → 写 `task.input` 事件 + `pending` 状态；携带 `parent_ids` 供父边写入 |
| `PromoteSuccessRecord` | 同上 | 写 `task.success` 事件，并把 pending 晋升为 `success`，`current_event_id` 推进到 `success_id` |
| `PromoteFailedRecord` | 同上 | 写 `task.error` 事件，并把 pending 晋升为 `failed`，`current_event_id` 推进到 `error_id` |
| `UpdateRetryRecord` | 同上 | 写 `task.retry` 事件，更新 pending 的 `retry_times` / 最近错误 / `current_event_id`，状态仍为 `pending` |
| `PromoteSkippedRecord` | 同上 | 写 `task.skip` 事件，并把 pending 晋升为 `skipped`，`current_event_id` 推进到 `skip_id` |
| `InsertTerminationInputRecord` | 同上 | 只写 `termination.input` 事件，不触碰 `status` |
| `InsertTerminationMergeRecord` | 同上 | 写 `termination.merge` 事件并写入多条父边，不触碰 `status` |
| `LifecycleSpout` / `LifecycleInlet` | 同上 | 后台 sqlite 写入器与记录入口；由 `LifecycleObserver` 内部装配，测试不直接实例化 |
| `load_event_record` / `load_event_parent_ids` | `celestialflow.persist.util_sqlite` | 按事件 ID 读取事件本身及其父事件 ID 列表 |
| `load_task_error_records` / `load_task_result_records` | 同上 | 按节点读取 task-error / task-result 对 |
| `connect_db` | 同上 | 建立连接并负责表结构初始化 |
| 事件类型 | `celestialflow.observer` | `TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskRetryEvent` / `TaskSkipEvent` / `TerminationInputEvent` / `TerminationMergeEvent` |

## sqlite 表结构

| 表 | 语义 | 关键列 |
|----|------|--------|
| `status` | 当前状态快照（每个输入事件一行） | `input_event_id`（唯一）、`current_event_id`（唯一）、`ts`、`node`、`status`、`error_type`、`error_message`、`task_json`、`result_json`、`retry_times` |
| `events` | 不可变事件账本 | `event_id` 主键、`event_type`、`node`、`ts` |
| `event_parents` | 事件因果边 | `(event_id, parent_id)` 复合主键，外键级联删除 |

`status` 用两个事件指针区分身份与进度：`input_event_id` 标识“哪次输入”，`current_event_id` 指向该输入当前演化到的事件（成功后为 `success_id`、失败后为 `error_id`、跳过为 `skip_id`、重试为 `retry_id`）。

## 记录映射

| 事件 | 产生的记录 | 落库语义 |
|------|-----------|---------|
| `TaskInputEvent` | `InsertRecord(input_event_id=input_id, ts, node, task, parent_ids)` | 写 `task.input` 事件；`status` 新增 `pending` 行，两个事件指针均为 `input_id` |
| `TaskSuccessEvent` | `PromoteSuccessRecord(input_event_id=task_id, success_id, ts, node, result)` | 写 `task.success` 事件（父边为 `task_id`）；`status="success"`，`current_event_id=success_id`，清空错误字段，写 `result_json` |
| `TaskFailEvent` | `PromoteFailedRecord(input_event_id=task_id, error_id, ts, node, error_type, error_message)` | 写 `task.error` 事件（父边为 `task_id`）；`status="failed"`，`current_event_id=error_id` |
| `TaskRetryEvent` | `UpdateRetryRecord(input_event_id=task_id, retry_id, ts, node, retry_times, error_type, error_message)` | 写 `task.retry` 事件（父边为 `task_id`）；只更新 `retry_times` / 最近错误 / `current_event_id`，状态仍为 `pending` |
| `TaskSkipEvent` | `PromoteSkippedRecord(input_event_id=task_id, skip_id, ts, node)` | 写 `task.skip` 事件（父边为 `task_id`）；`status="skipped"`，`current_event_id=skip_id`，清空错误字段 |
| `TerminationInputEvent` | `InsertTerminationInputRecord(termination_id, ts, node)` | 只写 `termination.input` 事件 |
| `TerminationMergeEvent` | `InsertTerminationMergeRecord(termination_id, ts, node, parent_ids)` | 写 `termination.merge` 事件及全部父边 |

## 测试覆盖矩阵

| 测试类 | 用例数 | 覆盖目标 |
|--------|--------|---------|
| `TestLifecyclePersistence` | 5 | 完整生命周期（失败 / 成功）与事件血缘、成功结果持久化、重试晋升、跳过晋升、终止事件 |

## 关键测试场景

### `test_lifecycle_persistence`

覆盖 `输入 → 失败` 与 `输入 → 成功` 两条链路（s1 / s2）。

- s1：`TaskInputEvent("s1", "data1", ..., input_id=1)` 写入 `task.input` 事件与 pending 状态；随后 `TaskFailEvent(..., error_id=21)` 晋升为 failed。
- s2：`TaskInputEvent("s2", ..., input_id=2)` + `TaskSuccessEvent(..., success_id=3)` 晋升为 success。
- 断言 `db_path` 存在且后缀为 `.sqlite3`；`load_task_error_records(db_path, "s1") == [("data1", ("ValueError", "oops"))]`。
- 事件账本：事件 1 为 `task.input` / `s1` 且无父边；事件 21 为 `task.error` / `s1` 且父边为 `[1]`；事件 3 为 `task.success` / `s2` 且父边为 `[2]`。
- 状态表按 `id` 升序断言 `(input_event_id, current_event_id)` 为 `[(1, 21), (2, 3)]`，并逐字段核对 `node` / `status` / `error_type` / `error_message` / `task_json` / `result_json`；两条记录的 `ts` 均大于 0。

### `test_success_persistence`

- s1、s2 各发送输入 + 成功事件（结果 100 / 200），`success_id` 分别为 2 / 4。
- 断言 `load_task_result_records(db_path, "s1") == [("task1", 100)]`，证明结果按节点配对读回。

### `test_retry_persistence`

- s1：输入 1 → 两次 `TaskRetryEvent`（`retry_id` 11、12，`retry_times` 1、2）→ 成功事件 3。
- s2：输入 2 → 两次重试（`retry_id` 13、14）→ 失败事件 22。
- 断言所有状态事件的父边都指向所属输入事件：11/12/3 的父边为 `[1]`，13/14/22 的父边为 `[2]`。
- 状态表 `(input_event_id, current_event_id, retry_times)` 为 `[(1, 3, 2), (2, 22, 2)]`：成功后 `current_event_id` 为 `success_id`，失败后为 `error_id`，重试次数在晋升时保留。
- 成功行错误字段为空且 `result_json` 为 `"ok"`；失败行保留最终错误 `("ValueError", "final boom")` 且 `result_json` 为 `null`。

### `test_skip_persistence`

- s1：输入 1 + `TaskSkipEvent(..., skip_id=31)`，状态晋升为 `skipped` 且 `current_event_id=31`。
- s2：输入 2 + 成功事件 3，作为对照。
- 断言 `(input_event_id, current_event_id, status)` 为 `[(1, 31, "skipped"), (2, 3, "success")]`；跳过行错误字段为空、`task_json` 为 `"skip_me"`、`result_json` 为 `null`。

### `test_termination_events_persist_to_event_tables`

- 发送两条 `TerminationInputEvent`（`termination_id` 41、42）和一条 `TerminationMergeEvent(parent_ids=[41, 42], termination_id=50)`。
- 断言事件 41 的类型为 `termination.input` 且父边为空；事件 50 的类型为 `termination.merge` 且父边为 `[41, 42]`。
- 该用例表明终止事件只进入事件账本，不产生 `status` 行。

## 数据流

```mermaid
flowchart LR
    E[观测事件] --> O[LifecycleObserver.on_event]
    O -->|InsertRecord| I[LifecycleInlet.send]
    O -->|PromoteSuccessRecord| I
    O -->|PromoteFailedRecord| I
    O -->|UpdateRetryRecord| I
    O -->|PromoteSkippedRecord| I
    O -->|InsertTermination*Record| I
    I -->|队列| S[LifecycleSpout 后台线程]
    S --> T[(status 当前状态)]
    S --> V[(events 事件账本)]
    S --> P[(event_parents 事件血缘)]
    T --> A[load_task_error_records]
    T --> B[load_task_result_records]
    V --> C[load_event_record]
    P --> D[load_event_parent_ids]
```

## 运行方式

```bash
# 全部执行
pytest tests/persist/test_lifecycle.py -v

# 按关键字匹配
pytest tests/persist/test_lifecycle.py -k "lifecycle" -v
pytest tests/persist/test_lifecycle.py -k "success" -v
pytest tests/persist/test_lifecycle.py -k "retry" -v
pytest tests/persist/test_lifecycle.py -k "skip" -v
pytest tests/persist/test_lifecycle.py -k "termination" -v
```

## 注意事项

- 测试通过 `monkeypatch.chdir(tmp_path)` 把工作目录切到临时目录，sqlite 文件写入临时目录下的 `lifecycles/<日期>/flow_lifecycle(<时间>).sqlite3`，测试结束后自动清理。
- 每个用例都显式 `start()` / `stop()` 观察者；`stop()` 会提交剩余事务并关闭 sqlite 连接。
- 失败 / 跳过 / 成功只推进 `current_event_id`，`input_event_id` 始终保持为任务输入事件 ID；这使同一任务的多次演化可以共享一个状态行，同时事件账本保留完整血缘。
- 重试事件会新增 `task.retry` 事件并把 `current_event_id` 推进到 `retry_id`，但状态仍为 `pending`，后续成功 / 失败再继续推进指针。
- `LifecycleInlet` / `LifecycleSpout` 由 `LifecycleObserver` 在内部成对创建，测试不直接碰队列，入队统一走 `LifecycleInlet.send(record)`。
- 相关实现在 `src/celestialflow/persist/core_lifecycle.py` 与 `src/celestialflow/persist/util_sqlite.py`。
