# src/celestialflow/assembly/__init__.py

> 📅 最后更新日期: 2026/11/26

`assembly` 是 CelestialFlow 的**运行期资源装配模块**。它把一次运行所需的观察者、后台持久化与推送通道、节拍时钟集中创建、注册、启动和回收，避免 `TaskGraph.run()` 与 `TaskExecutor.run()` 各自重复实现生命周期管理。

模块只再导出 `core_run.py` 中的两个公开入口：

- `run_local_resources`：本地运行（无上报）；
- `run_reporting_resources`：带远程上报的运行。

两者都是 `contextmanager`，在 `with` 进入时完成资源装配，退出时按固定顺序收尾。上下文**不产出值**（`yield None`）。

> 包级 `__init__.py` 只导出这两个函数；`assembly` 不会被 `celestialflow/__init__.py` 再导出，需要时从 `celestialflow.assembly` 导入。

## 导出符号

```python
__all__ = [
    "run_local_resources",
    "run_reporting_resources",
]
```

| 导出符号 | 来源 | 说明 |
|---------|------|------|
| `run_local_resources` | `core_run.py` | 本地资源上下文：指标、lifecycle、log + 节拍时钟，不涉及上报与任务注入 |
| `run_reporting_resources` | `core_run.py` | 上报资源上下文：在本地资源之上追加 `PushObserver`、`SnapshotTicker`、`InjectionTicker` |

## 装配范围

| 资源 | `run_local_resources` | `run_reporting_resources` |
|------|:---------------------:|:-------------------------:|
| `MetricsObserver`（指标写模型） | ✅ 内部创建并注册 | ✅ 内部创建并注册 |
| `LifecycleObserver` | ✅ | ✅ |
| `LogObserver` | ✅ | ✅ |
| `PushObserver` | ❌ | ✅ |
| `SnapshotTicker` | ❌ | ✅ 注册进 `tickers` |
| `InjectionTicker`（配合 `InjectionTarget`） | ❌ | ✅ 注册进 `tickers` |
| `TickClock` | ✅ | ✅ |

> `MetricsObserver` 是**只写模型**：它被注册到调用方传入的 `ObserverHub` 中，由节点事件驱动计数；它的只读视图会传给 `LogObserver` 与 `PushObserver`，用于日志汇总和状态快照。

## 结构关系

```mermaid
flowchart TD
    subgraph Entry["assembly 入口"]
        RL["run_local_resources<br/>本地上下文"]
        RR["run_reporting_resources<br/>上报上下文"]
    end

    subgraph Common["公共部分（两个入口共有）"]
        M["MetricsObserver<br/>指标写模型"]
        L["LifecycleObserver<br/>SQLite 生命周期"]
        G["LogObserver<br/>文本日志"]
        C["TickClock<br/>时钟（唯一时间源）"]
    end

    subgraph Report["上报链路（仅上报入口）"]
        PO["PushObserver<br/>事件转推送记录"]
        ST["SnapshotTicker<br/>按拍快照"]
        IT["InjectionTicker<br/>按拍拉取注入"]
        IH["InjectionTarget<br/>任务图"]
    end

    RL --> M
    RL --> L
    RL --> G
    RL --> C
    RR --> M
    RR --> L
    RR --> G
    RR --> C
    RR --> Report

    ST -->|push_snapshot| PO
    IT -->|inject_tasks / inject_terminations| IH
    C -->|驱动| ST
    C -->|驱动| IT
```

## 使用示例

```python
from celestialflow.assembly import run_local_resources, run_reporting_resources
from celestialflow.observer import ObserverHub
from celestialflow.runtime import ReportConfig
from celestialflow.ticker import TickHub

# 1. 本地运行：无上报、无网络 IO
with run_local_resources(
    ObserverHub(),
    TickHub(),
    log_level="info",
    interval=1.0,
):
    print("本地运行期资源已启动")

# 2. 启用上报：需要 127.0.0.1:5005 上存在上报服务
class DemoGraph:
    def inject_tasks(self, tasks) -> None:
        print("inject tasks:", list(tasks))

    def inject_terminations(self, nodes) -> None:
        print("inject terminations:", list(nodes))


with run_reporting_resources(
    ObserverHub(),
    TickHub(),
    DemoGraph(),
    log_level="debug",
    interval=1.0,
    report=ReportConfig("http://127.0.0.1:5005"),
):
    print("带上报的运行期资源已启动")
```

运行后会在当前工作目录生成：

- `lifecycles/<日期>/flow_lifecycle(<时间>).sqlite3`
- `logs/flow_log(<日期>).log`

## 注意事项

1. **每次进入都会追加观察者**：`MetricsObserver`、`LifecycleObserver`、`LogObserver`（以及上报入口的 `PushObserver`）都由入口新建并 `add_observer()` 到传入的 hub。不要在同一个 hub 上反复进入上下文，否则会出现重复计数和重复落盘。
2. **`log_level` 会先规范化**：大小写不敏感、会去除首尾空白；非法级别抛 `InvalidOptionError`，非字符串抛 `ConfigurationError`。
3. **`interval` 必须为正**：`TickClock` 构造时校验，`<= 0` 抛 `ConfigurationError`。
4. **上报入口才处理上报**：`run_local_resources` 不接收 `report` 与 `injection_target`，独立节点与本地图运行不参与远程上报和任务注入。
5. **上下文不产出 db_path**：需要 lifecycle 数据库路径时，通过 `observers.find(LifecycleObserver)` 取回观察者再读取其 `db_path`。
6. **收尾顺序固定**：`clock.stop()` → `tickers.stop()` → `observers.stop()`，详见 [`core_run.md`](./core_run.md)。
