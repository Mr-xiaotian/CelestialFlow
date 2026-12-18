# tests/reporter/test_push.py

> 📅 最后更新日期: 2026/12/18

## 作用

验证 `celestialflow.reporter.core_push` 的推送链路：

- `PushObserver.on_event(event)` 把 `GraphStartEvent` / `TaskFailEvent` 分别映射为 `GraphStartRecord` / `TaskFailRecord`，把 `GraphEndEvent` 展开为「终态快照 + 会话下线」两条记录依次入队；
- `PushSpout.handle_record(record)` 按记录类型 POST 到不同端点，非 2xx 时抛 `ReporterError`；
- 后台线程消费队列、单条失败不致死线程、`stop()` 时关闭 HTTP 会话；
- `NullPushSpout` 不建立 HTTP 会话并直接丢弃记录。

## 核心测试对象

| 对象 | 来源 | 说明 |
|------|------|------|
| `PushObserver` | `celestialflow.reporter` | 观察者门面：构造参数 `(session_id, base_url, metrics_view, timeout=3.0)`；`start()` / `stop()` 管理 spout；另有 `push_snapshot()` 供节拍调用 |
| `PushInlet` | 同上 | 记录入口，`send(record)` 写入绑定 spout 的队列 |
| `PushSpout` | 同上 | 推送 spout，按记录类型分发端点；自持 `requests.Session` |
| `NullPushSpout` | 同上 | 空实现 spout，消费到的记录直接丢弃 |
| `GraphStartRecord` / `GraphEndRecord` / `TaskFailRecord` / `SnapshotRecord` | `celestialflow.reporter` | 4 个冻结 dataclass，联合为 `PushRecord` |
| `GraphStartEvent` / `GraphEndEvent` / `TaskFailEvent` | `celestialflow.observer` | 入队映射的三种事件 |
| `NodeMetrics` | `celestialflow.runtime.util_types` | 图结束补推快照时的指标类型 |
| `ReporterError` | `celestialflow.runtime.util_errors` | 非 2xx 响应的预期异常 |
| `wait_until` | `tests/conftest.py` | 轮询等待后台线程消费完成（默认 5 秒超时） |

## 关键假对象与辅助函数

| 名称 | 用途 |
|------|------|
| `FakePostResponse` | 模拟响应：可配置 `ok` 与 `status_code` |
| `FakePushSession` | `requests.Session` 替身：`post()` 记录 `(url, json, timeout)`；`close()` 置 `closed = True` |
| `FakeMetricsView` | `MetricsView` 替身：`get_node_metrics()` 查表、`get_graph_metrics()` 返回整图字典 |
| `_fail_event(...)` | 构造 `TaskFailEvent(node, task, f"({task})", exception, task_id=1, error_id, timestamp=1.0)`；关键字参数默认 `error_id=21`、`node="s1"`、`task="data1"`、`exc=ValueError("oops")`，时间戳固定为 `1.0` |
| `_start_event()` | 构造带图元信息的 `GraphStartEvent`（`g1` / `thread` / `is_dag=True` / 两节点及 `node_meta`，`timestamp=123.0`） |
| `_dequeue(observer)` | 从 `observer.spout.get_queue()` 同步取一条记录，不启动线程 |

## 测试覆盖矩阵

| 用例 | 覆盖目标 |
|------|---------|
| `test_observer_maps_task_fail_event` | 失败事件 → `TaskFailRecord`，`event_id` / `node` / `task_json` / `error_type` / `error_message` / `ts` |
| `test_observer_maps_graph_start_event` | 图启动事件 → `GraphStartRecord`，图元字段完整透传 |
| `test_observer_maps_graph_end_event_to_snapshot_then_shutdown` | 图结束事件 → 先 `SnapshotRecord`、后 `GraphEndRecord` |
| `test_spout_pushes_task_fail_to_push_error_endpoint` | `POST /api/push_error` 及载荷字段 |
| `test_spout_pushes_graph_start_to_graph_meta_endpoint` | `POST /api/push_graph_meta` 及顶层图元字段 |
| `test_spout_pushes_graph_end_to_shutdown_endpoint` | `POST /api/shutdown_session`，载荷仅 `session_id` |
| `test_handle_record_raises_reporter_error_on_failure` | 非 2xx 时 `handle_record` 抛 `ReporterError` |
| `test_observer_thread_drains_records_and_closes_session` | 后台线程消费两条记录、队列清空、`stop()` 后会话关闭 |
| `test_observer_thread_survives_push_failure` | 持续失败不致死线程，记录仍被消费，线程可正常停止 |
| `test_null_spout_discards_records` | `NullPushSpout` 不创建 session，记录被排空 |

## 关键行为细节

### 事件 → 记录映射

| 事件 | 产生的记录 | 使用字段 |
|------|-----------|---------|
| `GraphStartEvent` | `GraphStartRecord` | `graph`、`graph_mode`、`is_dag`、`nodes`、`edges`、`source_nodes`、`node_meta`；记录 `start_time ← event.timestamp` |
| `GraphEndEvent` | `SnapshotRecord` + `GraphEndRecord` | 快照由 `to_status_snapshot(metrics_view.get_graph_metrics())` 生成；下线记录无字段；事件的 `graph` / `elapsed` / `timestamp` 不进入记录 |
| `TaskFailEvent` | `TaskFailRecord` | `event_id ← error_id`、`node`、`task_json ← to_persisted_payload(task)`、`error_type ← exception 类型名`、`error_message ← str(exception)`、`ts ← event.timestamp` |
| 其它事件 | 不入队 | `match` 的 `case _: pass` |

- 图结束事件连续入队两条记录，因此快照一定先于下线被发送。
- `task_json` 经过 `to_persisted_payload`，不可序列化对象会被投影为可持久化形态。
- `error_id` 在记录中字段名为 `event_id`。

### 记录 → 端点

| 记录 | 端点 | 载荷要点 |
|------|------|---------|
| `GraphStartRecord` | `{base_url}/api/push_graph_meta` | `session_id` + 全部图元字段（顶层平铺） |
| `GraphEndRecord` | `{base_url}/api/shutdown_session` | 仅 `{"session_id": ...}`，不发送结束时间 / 耗时 |
| `TaskFailRecord` | `{base_url}/api/push_error` | `session_id`、`event_id`、`node`、`task_json`、`error_type`、`error_message`、`ts` |
| `SnapshotRecord` | `{base_url}/api/push_snapshot` | `session_id`、`snapshot`、`timestamp = time.time()` |

- 每次 POST 都带 `timeout=self.timeout`（构造默认 `3.0`）；测试只解包为 `_timeout`，不改写断言。
- `graph_end` 的语义是“会话下线通知”：服务端收到后把会话标记为结束，会话数据与错误库仍保留。

### 后台线程与失败隔离

- `PushSpout.start()` 通过 `BaseSpout._before_start()` 创建 `requests.Session`，随后启动 daemon 线程循环 `get_queue()`。
- `handle_record` 抛出的 `ReporterError` 由 `BaseSpout` 的消费循环捕获并打印，线程继续消费；`get_pending_count()` 在 `finally` 中递减。
- `stop()` 向队列放入终止信号并 `join`（最多 5 秒），线程退出后 `_after_stop()` 关闭 session。
- 线程用例用 `monkeypatch.setattr(push_module.requests, "Session", lambda: session)` 注入假会话，并通过 `wait_until` 等待消费完成。
- `test_observer_thread_survives_push_failure` 使用 `ok=False` 的会话，只等待 `get_pending_count() == 0`，最后断言 `session.closed`，证明失败不会阻塞停止。

### Null 版本

`NullPushSpout` 覆写 `handle_record` 为直接丢弃，且没有覆写 `_before_start`，因此不创建任何 `requests.Session`。测试把 `requests.Session` 替换为 `pytest.fail(...)`，若被调用会立刻失败；随后启动、入队两条记录、等待队列排空并停止。

## 运行方式

```bash
# 全部执行
uv run pytest tests/reporter/test_push.py -v

# 仅映射
uv run pytest tests/reporter/test_push.py -k "maps" -v

# 仅端点推送
uv run pytest tests/reporter/test_push.py -k "endpoint" -v

# 仅后台线程
uv run pytest tests/reporter/test_push.py -k "thread" -v

# 仅 Null 实现
uv run pytest tests/reporter/test_push.py -k "null" -v
```

## 注意事项

- 非线程用例直接给 `spout.session` 赋假会话以绕过 `start()`；`session` 是 `PushSpout` 的公开属性，若重命名需同步修改测试。
- 线程用例依赖 `tests/conftest.py` 的 `wait_until`（通过根 `conftest` 导入），默认超时 5 秒；实际耗时应远小于该值。
- 队列中可能残留已入队但未消费的记录，测试通过 `observer.spout.get_queue().get()` 同步取出，不启动线程。
- 图结束时的终态快照依赖传入的 `metrics_view`；`FakeMetricsView` 默认返回空字典，因此断言 `first.snapshot == {}`。
- 相关实现见 `src/celestialflow/reporter/core_push.py`，语义说明见 `docs/zh-CN/src/reporter/core_push.md`。
