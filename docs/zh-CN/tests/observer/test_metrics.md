# tests/observer/test_metrics.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证 `celestialflow.observer.MetricsObserver` 的事件驱动指标聚合逻辑：外部 / 上游输入计数、成功 / 失败 / 跳过计数、节点运行状态维护，以及按节点隔离的图级指标视图。测试构造的 `TaskInputEvent` 显式携带 `parent_ids`，用于明确外部注入与上游投递两种来源的事件形态。`MetricsObserver` 是框架当前唯一的指标观察者实现，随事件更新并对外提供只读指标快照。

## 核心测试对象

| 类 / 函数 | 来源 | 说明 |
|-----------|------|------|
| `MetricsObserver` | `celestialflow.observer` | 指标观察者，消费 `NodeStartEvent` / `NodeEndEvent` / `TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskSkipEvent` 事件并聚合指标 |
| `get_node_metrics(name)` | MetricsObserver | 返回单节点指标；未登记节点返回 `None` |
| `get_graph_metrics()` | MetricsObserver | 返回所有已登记节点的指标快照映射 |
| `NodeStatus` | `celestialflow.runtime.util_types` | 节点状态枚举（`NOT_STARTED` / `RUNNING` / `STOPPED`） |
| `_external_input` / `_upstream_input` | 工具函数 | 构造外部输入（`input_id=1`、`parent_ids=()`）与上游投递（`input_id=2`、`parent_ids=(1,)`、带 `from_node`）的 `TaskInputEvent` |

## 测试覆盖矩阵

### `TestMetricsObserverStorage` — 存储与读取

| 用例 | 覆盖目标 |
|------|---------|
| `test_unknown_node_returns_none` | 未登记节点的 `get_node_metrics("ghost")` 返回 `None` |

### `TestMetricsObserverEvents` — 事件聚合

| 用例 | 覆盖目标 |
|------|---------|
| `test_external_input_counted` | 外部输入（`from_node=None`、`parent_ids=()`）只增加接收方计数：`external_input == 1`、`input_total == 1` |
| `test_upstream_input_updates_both_sides` | 上游投递（`from_node="src"`、`parent_ids=(1,)`）同时写接收方上游计数 `upstream_counts` 与来源方下游计数 `downstream_counts` |
| `test_success_fail_skip_counts` | 成功 / 失败 / 跳过事件分别写入 `succeeded` / `failed` / `skipped`，`processed` 为三者之和 |
| `test_node_status_transitions` | `on_event(NodeStartEvent("a", "serial", 1, 10.0))` 后状态为 `RUNNING`，`start_time == 10.0`（直接来自事件的 `start_time`，不在回调内采样 `time.time()`）、`end_time == 0.0`；`on_event(NodeEndEvent("a", "serial", 1, 0.5, 20.0))` 后状态为 `STOPPED` 且 `end_time == 20.0` |

### `TestMetricsObserverGraphView` — 图级视图

| 用例 | 覆盖目标 |
|------|---------|
| `test_cells_are_isolated_between_nodes` | 不同节点的存储格互不影响：仅被操作节点的 `succeeded` 变化 |
| `test_graph_metrics_covers_all_registered_nodes` | `get_graph_metrics()` 覆盖所有已登记节点（`{"a", "b"}`） |

## 关键数据流

```mermaid
flowchart LR
    In[TaskInputEvent] --> M[MetricsObserver.on_event]
    Ok[TaskSuccessEvent] --> M
    Fail[TaskFailEvent] --> M
    Skip[TaskSkipEvent] --> M
    Start[NodeStartEvent] --> M
    End[NodeEndEvent] --> M
    M --> Cell[按节点存储格聚合]
    Cell --> G[get_node_metrics / get_graph_metrics]
```

> 指标按节点隔离存储；`downstream_counts` / `upstream_counts` 记录节点间实际的数据投递方向与次数。

## 运行方式

```bash
# 全部执行
pytest tests/observer/test_metrics.py -v

# 仅运行存储 / 读取测试
pytest tests/observer/test_metrics.py -k "Storage" -v

# 仅运行事件聚合测试
pytest tests/observer/test_metrics.py -k "Events" -v

# 仅运行图级视图测试
pytest tests/observer/test_metrics.py -k "GraphView" -v
```

## 注意事项

- `MetricsObserver` 以纯事件驱动方式更新指标，测试直接构造事件对象并调用 `on_event(event)` 模拟生命周期，无需运行实际任务图。
- 节点时间戳完全由事件驱动：`NodeStartEvent` 分支取 `event.start_time` 写入 `NodeMetrics.start_time` 并把 `end_time` 重置为 `0.0`；`NodeEndEvent` 分支取 `event.end_time` 写入 `NodeMetrics.end_time`。因此用例可以直接用 `10.0` / `20.0` 这类固定值断言，无需容忍时钟抖动。
- 上游投递一方面写接收方（`upstream_counts` / `upstream_input`），另一方面写来源方（`downstream_counts`），两者在同一事件内完成。
- `TaskInputEvent.parent_ids` 是事件血缘字段（上游成功事件 ID 元组），外部直接注入时为空元组。`MetricsObserver` 的聚合分支不读取该字段，仅按 `from_node` 是否为空区分外部 / 上游输入；测试显式构造两种形态以固定事件契约。
- 相关实现位于 `src/celestialflow/observer/core_metrics.py`。