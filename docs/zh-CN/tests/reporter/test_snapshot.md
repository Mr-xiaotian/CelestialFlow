# tests/reporter/test_snapshot.py

> 📅 最后更新日期: 2026/12/18

## 作用

验证上报模块的状态快照链路：

- `to_status_snapshot()` 把 `NodeMetrics` 映射投影为推送载荷；
- `SnapshotTicker.on_tick()` 读取一次整图指标，经 `PushObserver.push_snapshot()` 入队一条 `SnapshotRecord`；
- `PushSpout` 把快照记录推送到 `/api/push_snapshot`。

> 图结束时的终态快照补推由 `PushObserver.on_event(GraphEndEvent)` 负责，相关用例位于 `test_push.md`，本文件不覆盖。

## 核心测试对象

| 对象 | 来源 | 说明 |
|------|------|------|
| `to_status_snapshot(metrics)` | `celestialflow.reporter.util_snapshot` | 节点指标 → 状态字典的纯投影函数 |
| `SnapshotTicker(metrics_view, sink)` | `celestialflow.reporter` | `Ticker` 子类；每拍投影一次整图指标并调用 `sink.push_snapshot()` |
| `PushObserver` | `celestialflow.reporter` | 满足 `SnapshotSink` 协议，`push_snapshot()` 把快照包装为 `SnapshotRecord` 入队 |
| `PushSpout` / `SnapshotRecord` | `celestialflow.reporter` | 快照记录与推送 spout |
| `NodeMetrics` / `NodeStatus` | `celestialflow.runtime.util_types` | 指标快照与节点状态枚举 |
| `TickEvent` | `celestialflow.ticker` | 直接构造，不启动时钟 |

## 关键假对象与辅助函数

| 名称 | 用途 |
|------|------|
| `FakeMetricsView` | 实现 `get_node_metrics()` / `get_graph_metrics()` 的只读视图替身；`graph_calls` 记录 `get_graph_metrics()` 调用次数 |
| `FakePushSession` | 记录 POST 的 `requests.Session` 替身，`post()` 返回固定成功响应 |
| `make_metrics(node, *, succeeded=0)` | 构造 `NodeStatus.RUNNING` 的 `NodeMetrics`：`start_time=1.0`、`end_time=0.0`，`external_input` / `input_total` / `succeeded` / `processed` 均为 `succeeded`，失败 / 跳过 / 待处理 / `running` 为 `0`，上下游计数为空字典 |
| `make_event(seq)` | 构造固定时间字段的 `TickEvent` |

## 测试覆盖矩阵

| 用例 | 覆盖目标 |
|------|---------|
| `test_to_status_snapshot_projects_node_metrics` | 投影输出的键集合与字段映射 |
| `test_handler_enqueues_snapshot_record` | `SnapshotTicker.on_tick` 入队一条 `SnapshotRecord`，且只读取一次整图指标 |
| `test_spout_pushes_snapshot_to_push_snapshot_endpoint` | `POST /api/push_snapshot` 的 URL 与载荷（`session_id` / `snapshot` / `timestamp`） |

## 关键行为细节

### 投影字段

`to_status_snapshot` 对每个节点输出以下键：

| 输出键 | 来源 `NodeMetrics` 字段 |
|--------|------------------------|
| `start_time` | `start_time` |
| `end_time` | `end_time` |
| `status` | `status`（`NodeStatus` 枚举，测试直接比较 `NodeStatus.RUNNING`） |
| `tasks_input` | `input_total` |
| `tasks_succeeded` | `succeeded` |
| `tasks_failed` | `failed` |
| `tasks_skipped` | `skipped` |
| `tasks_processed` | `processed` |
| `tasks_pending` | `pending` |
| `upstream_counts` | `upstream_counts` |
| `downstream_counts` | `downstream_counts` |

测试断言键集合为 `{"s1"}`，并核对 `start_time` / `end_time` / `status` / `tasks_input` / `tasks_succeeded` / `upstream_counts` / `downstream_counts`；其余字段由同一字典推导式保证。`NodeMetrics` 的 `running` 字段当前未出现在 `to_status_snapshot` 的输出中。

### 节拍触发路径

```mermaid
flowchart LR
    Tick[SnapshotTicker.on_tick] --> View[FakeMetricsView.get_graph_metrics]
    View --> Proj[to_status_snapshot]
    Proj --> Sink[PushObserver.push_snapshot]
    Sink --> Q[(SnapshotRecord 队列)]
    Q --> Spout[PushSpout.handle_record]
    Spout --> API["POST /api/push_snapshot"]
```

- `SnapshotTicker.on_tick` → `to_status_snapshot(metrics_view.get_graph_metrics())` → `sink.push_snapshot(snapshot)`。
- 测试断言从 `observer.spout.get_queue()` 取出的是 `SnapshotRecord`，`record.snapshot["s1"]["tasks_succeeded"] == 2`，且 `view.graph_calls == 1`，证明一次触发只读取一次整图指标。
- `SnapshotTicker` 只做投影与入队，不进行网络 IO。

### 推送载荷

- 端点：`{base_url}/api/push_snapshot`。
- 载荷：`{"session_id": ..., "snapshot": {...}, "timestamp": time.time()}`。
- 测试先调用 `observer.push_snapshot({"s1": {"status": 1}})` 入队，再同步取出记录交给 `PushSpout.handle_record`，断言 `payload["snapshot"] == {"s1": {"status": 1}}` 且 `payload["timestamp"] > 0`。

## 运行方式

```bash
# 全部执行
uv run pytest tests/reporter/test_snapshot.py -v

# 仅投影函数
uv run pytest tests/reporter/test_snapshot.py -k "status_snapshot" -v

# 仅处理器
uv run pytest tests/reporter/test_snapshot.py -k "handler" -v

# 仅端点推送
uv run pytest tests/reporter/test_snapshot.py -k "endpoint" -v
```

## 注意事项

- 测试不启动 `TickClock`，直接调用 `on_tick`，因此不存在时序抖动。
- `FakeMetricsView.graph_calls` 用来确认一次触发只读取一次整图指标，避免处理器内部重复快照导致载荷不一致或额外开销。
- `SnapshotTicker` 的第二个参数是 `SnapshotSink` 协议，测试传入 `PushObserver`；入队后通过其内部 spout 队列同步取出。
- `spout.session` 直接赋假会话以绕过 `start()`，与 `test_push.py` 的做法一致。
- 相关实现见 `src/celestialflow/reporter/core_snapshot.py` 与 `src/celestialflow/reporter/util_snapshot.py`，语义说明见 `docs/zh-CN/src/reporter/core_snapshot.md`。
