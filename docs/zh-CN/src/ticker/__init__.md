# src/celestialflow/ticker/__init__.py

> 📅 最后更新日期: 2026/11/26

`ticker` 是 CelestialFlow 的**时间驱动模块**，由三层组成：

1. **时间源**：`TickClock` 在独立后台线程中按固定基准周期产生节拍；
2. **分发层**：`TickHub` 按各子 ticker 的 `tick_period` 过滤后逐层转发，hub 可以自由嵌套；
3. **叶子处理器**：`Ticker` 声明「每隔多少拍关心一次」并实现 `on_tick()`。

它与事件驱动的 `observer` / `funnel` 相互独立，可以在使用处按需组合。典型用途是 `reporter` 的上报链路：`SnapshotTicker` 按拍推送状态快照，`InjectionTicker` 每 5 拍拉取一次远程注入。

## 导出符号

```python
__all__ = [
    "DEFAULT_TICK_INTERVAL",
    "TickClock",
    "TickEvent",
    "TickHub",
    "Ticker",
]
```

| 符号 | 来源 | 说明 |
|------|------|------|
| `DEFAULT_TICK_INTERVAL` | `core_clock.py` | 默认基准周期 `1.0` 秒；图 / 节点运行入口以它为默认 `interval` |
| `TickClock` | `core_clock.py` | 时间源，后台守护线程按基准周期产生 `TickEvent` 并驱动根 ticker |
| `TickEvent` | `core_event.py` | 一次节拍的不可变时序快照（`seq`、`fired_at`、`wall_time`） |
| `TickHub` | `core_hub.py` | 节拍分发中心，本身也是 `Ticker`，可嵌套、可被注册进上层 hub |
| `Ticker` | `core_ticker.py` | 定时器叶子，声明 `tick_period` 并提供 `should_tick()` / `on_tick()` / `start()` / `stop()` / `handle_exception()` |

> `ensure_tick_period()` 定义在 `core_ticker.py`，但没有被包级 `__init__.py` 再导出；需要时从 `celestialflow.ticker.core_ticker` 直接导入。

## 类关系

```mermaid
classDiagram
    class TickEvent {
        +int seq
        +float fired_at
        +float wall_time
    }

    class Ticker {
        +int tick_period
        +should_tick(event) bool
        +set_tick_period(tick_period) None
        +on_tick(event) None
        +start() None
        +stop() None
        +handle_exception(exception) None
    }

    class TickHub {
        +add_ticker(ticker) None
        +remove_ticker(ticker) None
        +find(ticker_type) Ticker
        +on_tick(event) None
    }

    class TickClock {
        +start() None
        +stop() None
        +is_running() bool
        +get_interval() float
        +set_interval(interval) None
    }

    Ticker <|-- TickHub
    TickClock --> Ticker : 驱动根 ticker
    TickHub o-- Ticker : 持有子 ticker
    TickClock ..> TickEvent : 每拍创建
    TickHub ..> TickEvent : 转发
```

## 分层结构

```mermaid
flowchart LR
    subgraph Time["时间源"]
        C["TickClock<br/>后台守护线程<br/>基准周期 interval"]
    end

    subgraph Dispatch["分发层"]
        H["TickHub<br/>按 tick_period 过滤"]
        H2["嵌套 TickHub<br/>可继续缩放"]
    end

    subgraph Leaves["叶子 ticker"]
        S["SnapshotTicker<br/>tick_period=1"]
        I["InjectionTicker<br/>tick_period=5"]
        C2["自定义 Ticker"]
    end

    C -->|TickEvent| H
    H --> H2
    H --> S
    H --> I
    H2 --> C2
```

`TickClock` 只认识一个根 ticker；`TickHub` 负责广播。叶子 ticker 既可以挂在根 hub 上，也可以挂在任意嵌套 hub 下，从而形成树状节拍分发结构。

## 节拍缩放

所有 ticker 共享同一个 `TickClock` 的基准周期，但各自通过 `tick_period` 声明「每隔多少拍执行一次」：

```text
实际周期 = TickClock.interval × ticker.tick_period
```

| `interval` | `tick_period` | 实际周期 | 命中的 `seq` |
|:----------:|:-------------:|:--------:|:------------:|
| 1.0 秒 | 1 | 1 秒 | 1, 2, 3, 4, … |
| 1.0 秒 | 2 | 2 秒 | 1, 3, 5, 7, … |
| 1.0 秒 | 5 | 5 秒 | 1, 6, 11, 16, … |
| 0.5 秒 | 5 | 2.5 秒 | 1, 6, 11, 16, … |

> 过滤公式是 `(seq - 1) % tick_period == 0`，所以**第 1 拍始终命中**；运行期通过 `set_tick_period()` 修改后，相位会重新锚定到 `seq == 1`。

## 使用示例

下面的示例启动一个 0.1 秒基准周期的时钟，并让两个 ticker 分别每拍、每 2 拍执行一次。示例约 0.5 秒结束：

```python
import time

from celestialflow.ticker import TickClock, TickEvent, TickHub, Ticker


class CountingTicker(Ticker):
    def __init__(self, name: str, tick_period: int = 1) -> None:
        self.name = name
        self.tick_period = tick_period
        self.hits: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        self.hits.append(event.seq)
        print(f"{self.name}: seq={event.seq}")


hub = TickHub()
every = CountingTicker("every", tick_period=1)
every_other = CountingTicker("every-other", tick_period=2)
hub.add_ticker(every)
hub.add_ticker(every_other)

clock = TickClock(0.1, hub, name="demo-clock")
clock.start()
time.sleep(0.55)
clock.stop()

print("every:", every.hits)
print("every-other:", every_other.hits)
```

可能的输出（具体拍数取决于调度）：

```text
every: seq=1
every-other: seq=1
every: seq=2
every: seq=3
every-other: seq=3
every: seq=4
every: seq=5
every-other: seq=5
every: [1, 2, 3, 4, 5]
every-other: [1, 3, 5]
```

## 文件说明

| 文件 | 重点内容 |
|------|---------|
| [`core_clock.py`](./core_clock.md) | 后台时钟线程、计划时刻锚定、跳拍不追赶、启动/停止语义 |
| [`core_event.py`](./core_event.md) | `TickEvent` 三个字段的含义，monotonic 与墙钟的区别 |
| [`core_hub.py`](./core_hub.md) | 注册/注销、循环检测、写时复制、嵌套与逐 ticker 异常隔离 |
| [`core_ticker.py`](./core_ticker.md) | 过滤公式、运行期调速、资源生命周期钩子、异常处理契约 |

## 注意事项

1. **唯一时间源**：只有 `TickClock` 产生节拍；`TickHub` 与 `Ticker` 都不持有线程，也不自行计时。
2. **可嵌套**：hub 既可以作为时钟的根，也可以被注册进另一个 hub；循环引用会被拒绝。
3. **串行执行**：同一拍内所有命中的 ticker 在时钟线程中按注册顺序内联执行；慢 ticker 会推迟后续节拍，需要异步解耦时应把工作写入队列。
4. **不追赶**：处理超时导致错过若干周期时，时钟只推进计划锚点，不会连续补发积压节拍。
5. **异常隔离分两层**：ticker 的 `on_tick()` 抛异常交给它自己的 `handle_exception()`；若其再抛，交给所属 hub；再兜底失败才由时钟打印回溯并继续。
6. **包根再导出**：`TickClock` / `TickEvent` / `TickHub` / `Ticker` 同时被 `celestialflow/__init__.py` 再导出，可直接 `from celestialflow import TickClock, Ticker`；`DEFAULT_TICK_INTERVAL` 只在 `celestialflow.ticker` 内导出。
