# src/celestialflow/reporter/__init__.py

> 📅 最后更新日期: 2026/12/18

`reporter` 是 CelestialFlow 的**远程上报与任务注入模块**。它把框架内部的观测事件、指标快照与失败信息推送到远程服务，并按节拍从远程服务拉取待注入的任务与终止符。

模块由四部分组成：

| 文件 | 角色 |
|------|------|
| [`core_push.py`](./core_push.md) | `PushRecord` 四类记录、`PushSpout`、`NullPushSpout`、`PushInlet`、`PushObserver`：事件/快照 → HTTP 推送 |
| [`core_snapshot.py`](./core_snapshot.md) | `SnapshotSink`、`SnapshotTicker`：按拍读取指标并生成周期快照 |
| [`core_inject.py`](./core_inject.md) | `InjectionTarget`、`InjectionTicker`：按拍拉取远程注入 |
| [`util_snapshot.py`](./util_snapshot.md) | `to_status_snapshot()`：`NodeMetrics` → 状态推送载荷的纯投影函数 |

## 导出符号

```python
__all__ = [
    "GraphEndRecord",
    "GraphStartRecord",
    "InjectionTarget",
    "InjectionTicker",
    "NullPushSpout",
    "PushInlet",
    "PushObserver",
    "PushRecord",
    "PushSpout",
    "SnapshotRecord",
    "SnapshotTicker",
    "TaskFailRecord",
]
```

| 导出符号 | 来源 | 说明 |
|---------|------|------|
| `GraphStartRecord` | `core_push.py` | 图元信息推送记录 |
| `GraphEndRecord` | `core_push.py` | 会话下线记录，不携带字段 |
| `TaskFailRecord` | `core_push.py` | 任务失败推送记录 |
| `SnapshotRecord` | `core_push.py` | 图级状态快照推送记录 |
| `PushRecord` | `core_push.py` | 四类记录的联合类型 |
| `PushSpout` | `core_push.py` | 后台线程 spout，按记录类型调用对应 HTTP 端点 |
| `NullPushSpout` | `core_push.py` | 空推送 spout，消费记录后直接丢弃 |
| `PushInlet` | `core_push.py` | 推送记录入口，把记录送入绑定的 spout |
| `PushObserver` | `core_push.py` | 上报门面：事件/快照 → 记录，并管理 spout 启停 |
| `SnapshotTicker` | `core_snapshot.py` | 按拍生成并推送周期状态快照 |
| `InjectionTarget` | `core_inject.py` | 注入目标协议，只要求 `inject_tasks()` 与 `inject_terminations()` |
| `InjectionTicker` | `core_inject.py` | 按拍从 `/api/pull_injection` 拉取任务与终止符 |

> `SnapshotSink`（`core_snapshot.py` 中的协议）与 `to_status_snapshot()`（`util_snapshot.py`）没有被包级 `__init__.py` 再导出；需要时分别从 `celestialflow.reporter.core_snapshot` / `celestialflow.reporter.util_snapshot` 导入。

## 数据流

```mermaid
flowchart LR
    subgraph Obs["observer 事件源"]
        E["GraphStartEvent<br/>GraphEndEvent<br/>TaskFailEvent"]
    end

    subgraph Tick["ticker 时间源"]
        C["TickClock<br/>基准周期"]
        HB["TickHub"]
        ST["SnapshotTicker<br/>tick_period=1"]
        IT["InjectionTicker<br/>tick_period=5"]
    end

    subgraph Rep["reporter"]
        PO["PushObserver<br/>on_event / push_snapshot"]
        PI["PushInlet"]
        PS["PushSpout<br/>后台线程"]
        NS["NullPushSpout<br/>丢弃记录"]
    end

    subgraph Remote["远程服务"]
        A1["POST /api/push_graph_meta"]
        A2["POST /api/push_error"]
        A3["POST /api/push_snapshot"]
        A4["POST /api/shutdown_session"]
        A5["GET /api/pull_injection"]
    end

    E --> PO
    C --> HB
    HB --> ST
    HB --> IT
    ST -->|push_snapshot| PO
    PO --> PI
    PI --> PS
    PI -.-> NS
    PS --> A1
    PS --> A2
    PS --> A3
    PS --> A4
    IT --> A5
    IT -->|tasks / terminations| G["InjectionTarget<br/>通常是 TaskGraph"]
```

`PushObserver` 在 `GraphEndEvent` 上先入队终态快照、再入队下线通知；周期快照由 `SnapshotTicker` 主动调用 `push_snapshot()`，两条路径共用同一 `PushInlet` / `PushSpout`。

## 端点一览

| 方法 | 端点 | 触发来源 | 主要载荷 |
|------|------|---------|---------|
| `POST` | `/api/push_graph_meta` | `GraphStartEvent` → `PushObserver` | 会话 ID、图名、图模式、启动时间（`GraphStartEvent.timestamp`）、是否 DAG、节点、边、源节点、节点元信息 |
| `POST` | `/api/push_error` | `TaskFailEvent` → `PushObserver` | 会话 ID、`event_id`、节点、任务载荷、异常类型、异常消息、事件时间戳（`TaskFailEvent.timestamp`） |
| `POST` | `/api/push_snapshot` | `SnapshotTicker` 周期调用或 `GraphEndEvent` 终态补推 | 会话 ID、节点状态快照、发送时刻 |
| `POST` | `/api/shutdown_session` | `GraphEndEvent` → `PushObserver` | 仅会话 ID；服务端据此把会话标记为已结束 |
| `GET` | `/api/pull_injection` | `InjectionTicker.on_tick()` | 查询参数 `session_id`；响应含 `tasks` 与 `terminations` |

## 使用示例

### 离线检查推送记录

下面的示例直接使用记录类型与 `NullPushSpout`，不建立 HTTP 会话：

```python
from celestialflow.reporter import (
    GraphStartRecord,
    NullPushSpout,
    PushInlet,
    SnapshotRecord,
)


class PrintSpout(NullPushSpout):
    def handle_record(self, record) -> None:
        print(type(record).__name__)


spout = PrintSpout()
inlet = PushInlet().bind_spout(spout)
spout.start()
try:
    inlet.send(
        GraphStartRecord(
            graph="Demo",
            graph_mode="thread",
            start_time=0.0,
            is_dag=True,
            nodes=["A"],
            edges={"A": []},
            source_nodes=["A"],
            node_meta={"A": {}},
        )
    )
    inlet.send(SnapshotRecord(snapshot={"A": {"status": 2}}))
finally:
    spout.stop()
```

### 由图运行入口自动装配

生产代码通常不需要手动组装：`TaskGraph.run(..., report=ReportConfig(...))` 会通过 `assembly.run_reporting_resources()` 创建 `PushObserver`、`SnapshotTicker`、`InjectionTicker`，并用 `TickClock` 驱动注册进图自身 `tickers` 的节拍 hub：

```python
from celestialflow import ReportConfig, TaskExecutor, TaskGraph


def double(x: int) -> int:
    return x * 2


graph = TaskGraph(name="ReportedGraph")
worker = TaskExecutor("Worker", func=double)
graph.set_nodes([worker])

config = ReportConfig("http://127.0.0.1:5005")
graph.run({worker.get_name(): [1, 2, 3]}, report=config)
```

> 示例假设 `127.0.0.1:5005` 上存在可用的上报服务；单条推送失败只会打印回溯并丢弃，不会中断图运行。`run_async()` 同样接受 `report`。

## 注意事项

1. **推送失败不致命**：`PushSpout` 的后台线程会捕获单条记录的推送异常并打印回溯，该条记录被丢弃，线程继续消费后续记录。
2. **会话标识不透明**：`assembly` 用 `uuid4().hex` 生成 `session_id`，同时用于推送、下线通知与注入拉取；调用方无需关心其格式。
3. **终态快照与下线顺序固定**：两者由同一个 `PushObserver` 在 `GraphEndEvent` 中连续入队，终态快照一定先发送。
4. **注入会话自管理**：`InjectionTicker` 在 `start()` 建立 HTTP 会话、在 `stop()` 关闭，调用方无需再管理。
5. **不经过包根导出**：`from celestialflow import PushInlet` 会失败；请从 `celestialflow.reporter` 或其具体子模块导入。
6. **图级装配**：只有 `run_reporting_resources()`（由带 `report=` 的图运行触发）会装配上报与注入；独立节点与未启用上报的图不产生远程通信。
