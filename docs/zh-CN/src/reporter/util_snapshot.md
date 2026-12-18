# src/celestialflow/reporter/util_snapshot.py

> 📅 最后更新日期: 2026/12/18

`util_snapshot.py` 提供**指标投影**工具：把 `MetricsView.get_graph_metrics()` 返回的 `NodeMetrics` 映射转换为推送通道使用的状态字典。它被 `SnapshotTicker`（周期快照）与 `PushObserver`（图结束终态快照）共同复用，因此单独抽出，避免两处逻辑漂移。

本模块只做纯数据转换，不进行任何网络 IO、不持有状态。

## to_status_snapshot

```python
def to_status_snapshot(
    metrics: Mapping[str, NodeMetrics],
) -> dict[str, dict[str, Any]]:
    """
    将整图节点指标投影为状态推送载荷。

    :param metrics: 节点名称到指标快照的映射
    :return: 节点名称到状态字典的映射
    """
```

逐节点输出以下字段：

| `NodeMetrics` 字段 | 快照键 | 说明 |
|--------------------|--------|------|
| `start_time` | `start_time` | 节点进入运行状态的墙钟时间 |
| `end_time` | `end_time` | 节点退出运行状态的墙钟时间 |
| `status` | `status` | `NodeStatus`（`IntEnum`），JSON 序列化为整数 |
| `input_total` | `tasks_input` | 输入任务总数（外部注入 + 上游） |
| `succeeded` | `tasks_succeeded` | 成功任务数 |
| `failed` | `tasks_failed` | 失败任务数 |
| `skipped` | `tasks_skipped` | 跳过任务数 |
| `processed` | `tasks_processed` | 已处理任务数（成功 + 失败 + 跳过） |
| `pending` | `tasks_pending` | 待处理任务数 |
| `running` | —（未投影） | 正在执行的任务数，当前不进入快照载荷 |
| `upstream_counts` | `upstream_counts` | 各上游节点提供任务数 |
| `downstream_counts` | `downstream_counts` | 发往各下游节点任务数 |

> `node`、`external_input`、`upstream_input` 与 `running` 不进入快照：节点名已是外层映射的键，外部/上游输入的信息已汇总在 `tasks_input` 中；`running` 指标目前未上报，若需要请同步扩展 `to_status_snapshot()` 与远程上报协议。

## 数据流

```mermaid
flowchart LR
    V["MetricsView<br/>get_graph_metrics()"] --> M["{node: NodeMetrics}"]
    M --> P["to_status_snapshot()"]
    P --> S["{node: {status, tasks_*, ...}}"]
    S --> T["SnapshotTicker<br/>on_tick"]
    S --> O["PushObserver<br/>GraphEndEvent"]
    T --> Q["PushInlet → PushSpout"]
    O --> Q
```

## 使用示例

```python
from celestialflow.reporter.util_snapshot import to_status_snapshot
from celestialflow.runtime.util_types import NodeMetrics, NodeStatus

metrics = {
    "A": NodeMetrics(
        node="A",
        status=NodeStatus.STOPPED,
        start_time=100.0,
        end_time=100.1,
        external_input=2,
        upstream_input=0,
        input_total=2,
        succeeded=2,
        failed=0,
        skipped=0,
        processed=2,
        pending=0,
        running=0,
        upstream_counts={},
        downstream_counts={},
    )
}

print(to_status_snapshot(metrics))
```

输出：

```python
{
    "A": {
        "start_time": 100.0,
        "end_time": 100.1,
        "status": 2,
        "tasks_input": 2,
        "tasks_succeeded": 2,
        "tasks_failed": 0,
        "tasks_skipped": 0,
        "tasks_processed": 2,
        "tasks_pending": 0,
        "upstream_counts": {},
        "downstream_counts": {},
    }
}
```

也可以直接从真实指标观察者读取：

```python
from celestialflow.observer import MetricsObserver
from celestialflow.reporter.util_snapshot import to_status_snapshot

metrics = MetricsObserver()
snapshot = to_status_snapshot(metrics.get_graph_metrics())
```

## 注意事项

1. **纯函数**：相同输入总是得到相同输出，便于在 ticker 与观察者两条路径之间共享。
2. **键名与上报协议绑定**：`tasks_input` / `tasks_succeeded` 等键名直接进入 `/api/push_snapshot` 的 `snapshot` 字段，修改时需与远程服务同步。
3. **不深拷贝计数映射**：`upstream_counts` / `downstream_counts` 直接引用 `NodeMetrics` 中的字典；`NodeMetrics` 是不可变快照，调用方不应修改返回值中的这两个映射。
4. **`status` 是 `IntEnum`**：`NodeStatus` 作为 `int` 子类会被 `requests` 的 JSON 编码器序列化为整数。
