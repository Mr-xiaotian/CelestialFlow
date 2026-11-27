# src/celestialflow/assembly/core_run.py

> 📅 最后更新日期: 2026/11/26

`core_run.py` 实现两个运行期资源装配上下文，按「是否启用远程上报」拆分：

- `run_local_resources`：本地运行（无上报）入口。内部创建并注册指标观察者，装配 `lifecycle` / `log` 观察者，并用时钟驱动调用方传入的节拍 hub。`TaskExecutor` 单节点运行与 `report=None` 的 `TaskGraph` 运行都走这里。
- `run_reporting_resources`：带远程上报的入口。在本地资源之上追加 `PushObserver`，把状态快照 ticker 与任务注入 ticker 注册进节拍 hub，并以调用方传入的 `injection_target` 作为远端注入落点。

两个入口都是 `@contextmanager`，进入时启动观察者 / ticker / 时钟，退出时按固定逆序回收，**`yield None`（不再产出 lifecycle 数据库路径）**。

## 公开函数

```python
@contextmanager
def run_reporting_resources(
    observers: ObserverHub,
    tickers: TickHub,
    injection_target: InjectionTarget,
    *,
    log_level: str,
    interval: float,
    report: ReportConfig,
) -> Generator[None, None, None]: ...


@contextmanager
def run_local_resources(
    observers: ObserverHub,
    tickers: TickHub,
    *,
    log_level: str,
    interval: float,
) -> Generator[None, None, None]: ...
```

### 参数说明

| 参数 | 适用入口 | 类型 | 说明 |
|------|---------|------|------|
| `observers` | 两者 | `ObserverHub` | 运行主体自身的观察者 hub；入口会把指标、持久化与上报观察者追加进去 |
| `tickers` | 两者 | `TickHub` | 运行主体自身的节拍 hub；入口用它作为时钟根，并在上报模式下注册两个 ticker |
| `injection_target` | 上报入口 | `InjectionTarget` | 任务注入目标，通常是 `TaskGraph` 自身；需实现 `inject_tasks()` 与 `inject_terminations()` |
| `log_level` | 两者 | `str` | `LogObserver` 的过滤级别，进入时由 `normalize_log_level()` 规范化为大写 |
| `interval` | 两者 | `float` | 时钟基准周期（秒）；各 ticker 以自身 `tick_period` 缩放实际周期 |
| `report` | 上报入口 | `ReportConfig` | 远程上报配置（必填，无默认值）；地址取自 `report.url` |

> `log_level` / `interval` / `report` 都是**无默认值的关键字参数**。默认值由上层运行入口提供：`TaskGraph.run()` / `run_async()` / `restore_db()` 与 `BaseTaskNode.run()` / `run_async()` / `restore()` 都以 `DEFAULT_LOG_LEVEL` 与 `DEFAULT_TICK_INTERVAL` 作为自身参数默认值，再显式传下来。

### 返回值与异常

- 上下文不产出值（`with ...:` 不带 `as`），lifecycle 数据库路径请通过 `observers.find(LifecycleObserver)` 获取。
- `InvalidOptionError`：`log_level` 不在 `LEVEL_DICT` 允许集合中。
- `ConfigurationError`：`log_level` 不是字符串（由 `normalize_log_level()` 抛出），或 `interval <= 0`（由 `TickClock` 构造时抛出）。
- 上下文体内抛出的异常会在完成资源回收后继续向外传播。

## 装配内容

| 资源 | `run_local_resources` | `run_reporting_resources` |
|------|:---------------------:|:-------------------------:|
| `MetricsObserver`（指标写模型，内部创建并注册） | ✅ | ✅ |
| `LifecycleObserver` | ✅ | ✅ |
| `LogObserver(metrics, log_level)` | ✅ | ✅ |
| `PushObserver(session_id, report.url, metrics)` | ❌ | ✅ |
| `SnapshotTicker(metrics, push)` | ❌ | ✅ 注册进 `tickers` |
| `InjectionTicker(report.url, session_id, injection_target)` | ❌ | ✅ 注册进 `tickers` |
| `TickClock(interval, tickers)` | ✅ | ✅ |

两个入口都不再直接操作 `LifecycleSpout` / `LogSpout` / `LogInlet` / `PushInlet` / `PushSpout`：这些对象被封装在 `LifecycleObserver` / `LogObserver` / `PushObserver` 门面内部，装配层只与观察者门面交互。

## 启动顺序

```mermaid
sequenceDiagram
    autonumber
    participant Caller as 调用方
    participant R as run_*_resources
    participant Hub as ObserverHub
    participant TH as TickHub
    participant Clk as TickClock

    Caller->>R: 进入 with（传入 observers / tickers）
    R->>R: normalize_log_level(log_level)
    R->>R: 创建 MetricsObserver / LifecycleObserver / LogObserver
    opt 上报入口
        R->>R: 生成 session_id(uuid4().hex)<br/>创建 PushObserver
        R->>TH: add_ticker(SnapshotTicker)
        R->>TH: add_ticker(InjectionTicker)
    end
    R->>Hub: add_observer(metrics / lifecycle / log [/ push])
    R->>R: clock = TickClock(interval, tickers)
    R->>Hub: observers.start()
    R->>TH: tickers.start()
    R->>Clk: clock.start()
    R-->>Caller: yield None
    Caller->>R: 退出 with
    R->>Clk: clock.stop()
    R->>TH: tickers.stop()
    R->>Hub: observers.stop()
```

注册顺序（两者一致）：`MetricsObserver` → `LifecycleObserver` → `LogObserver`（上报入口再追加 `PushObserver`）。先注册指标写模型，保证 `LogObserver` 与 `PushObserver` 在读取指标视图时已能拿到最新计数。

启动顺序固定为 **观察者 → ticker 资源 → 时钟**：时钟最后启动，保证第一拍到来时观察者与各 ticker 都已就绪（运行期通过 `TickHub.add_ticker` 加入的 ticker 也会在 hub 已启动时立即 `start()`）。

## 收尾顺序

```mermaid
flowchart LR
    A["clock.stop()<br/>停止产生新节拍"] --> B["tickers.stop()<br/>释放各 ticker 资源"]
    B --> C["observers.stop()<br/>关闭 lifecycle / log / push"]
```

| 顺序 | 操作 | 原因 |
|:----:|------|------|
| 1 | `clock.stop()` | 先切断时间源，避免收尾过程中继续产生快照或注入请求 |
| 2 | `tickers.stop()` | 按注册逆序停止各 ticker 持有的资源（含运行期动态加入的 ticker）；单个失败不中断其余回收 |
| 3 | `observers.stop()` | 停止全部观察者：关闭 lifecycle SQLite、日志文件，并让 `PushObserver` 排空推送队列后关闭 HTTP 会话 |

三层 `try/finally` 逐层嵌套：即使 `clock.stop()` 抛错，`tickers.stop()` 与 `observers.stop()` 仍会执行；反之若 `observers.start()` 阶段就失败，后续 `finally` 也会对已创建的对象执行停止。

## 上报节奏

`TickClock` 以 `interval` 秒为基准周期，ticker 的实际周期为 `interval * tick_period`：

| Ticker | `tick_period` | 默认 `interval=1.0` 时的实际周期 | 行为 |
|--------|:-------------:|:------------------------------:|------|
| `SnapshotTicker` | 1（继承默认值） | 1 秒 | 读取整图指标并交给 `PushObserver` 异步推送状态快照 |
| `InjectionTicker` | 5 | 5 秒 | GET `/api/pull_injection`，把任务与终止符交给 `injection_target` |

图结束时的终态快照与会话下线由 `PushObserver` 在 `GraphEndEvent` 中按序补推，不依赖 ticker 的下一拍。

## 使用示例

### 本地运行（无上报）

```python
from celestialflow.assembly import run_local_resources
from celestialflow.observer import ObserverHub
from celestialflow.ticker import TickHub

hub = ObserverHub()
tickers = TickHub()

with run_local_resources(hub, tickers, log_level="info", interval=1.0):
    # 运行主体（节点或图）在这里执行，事件经 hub 分发给
    # MetricsObserver / LifecycleObserver / LogObserver
    pass
```

### 启用远程上报

```python
from collections.abc import Iterable, Mapping
from typing import Any

from celestialflow.assembly import run_reporting_resources
from celestialflow.observer import ObserverHub
from celestialflow.runtime import ReportConfig
from celestialflow.ticker import TickHub


class DemoGraph:
    """满足 InjectionTarget 协议的最小图对象。"""

    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None:
        print("任务注入:", {node: list(values) for node, values in tasks.items()})

    def inject_terminations(self, nodes) -> None:
        print("终止符注入:", list(nodes))


# 假设 127.0.0.1:5005 上存在上报服务；服务不可用时推送失败只在
# PushObserver 的后台线程中处理，不会中断任务图执行。
with run_reporting_resources(
    ObserverHub(),
    TickHub(),
    injection_target=DemoGraph(),
    log_level="debug",
    interval=1.0,
    report=ReportConfig("http://127.0.0.1:5005"),
):
    print("图执行中……")
```

### 运行期动态加入 ticker

```python
from celestialflow.assembly import run_local_resources
from celestialflow.observer import ObserverHub
from celestialflow.ticker import TickEvent, TickHub, Ticker


class Heartbeat(Ticker):
    tick_period = 3

    def on_tick(self, event: TickEvent) -> None:
        print(f"heartbeat seq={event.seq}")


tickers = TickHub()
with run_local_resources(ObserverHub(), tickers, log_level="info", interval=0.5):
    tickers.add_ticker(Heartbeat())  # hub 已启动，加入即 start()
```

## 注意事项

1. **不要重复进入同一个 hub**：每次进入都会追加新的指标 / lifecycle / log（以及上报）观察者，重复进入会导致计数翻倍、日志重复。
2. **上报链路按需装配**：`report=None` 的调用方应使用 `run_local_resources`，此时不会创建 `PushObserver`、`SnapshotTicker`、`InjectionTicker`，也没有任何网络 IO。选择哪个入口由 `TaskGraph._run_resources()` 负责。
3. **单节点运行没有注入目标**：`run_local_resources` 不接收 `injection_target`，独立运行的节点不会被远程注入任务。
4. **先启动 ticker 资源、后启动时钟**：保证第一拍到来时各 ticker 已就绪。
5. **收尾阶段可能抛异常**：ticker / spout 的 `stop()` 在后台线程未按时退出时会抛 `RuntimeStateError`；此时后续清理仍由外层 `finally` 继续执行。
6. **上下文不产出 db_path**：生命周期数据库路径由 `LifecycleObserver` 持有，通过观察者 hub 的 `find(...)` 获取。
