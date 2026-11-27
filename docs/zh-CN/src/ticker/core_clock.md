# src/celestialflow/ticker/core_clock.py

> 📅 最后更新日期: 2026/11/26

`core_clock.py` 定义**节拍时钟** `TickClock`：节拍树唯一的时间源头。它在独立后台线程中按固定基准周期产生 `TickEvent`，交给根 ticker（通常是 `TickHub`），再由根 ticker 逐层分发。

时钟不属于节拍树：它只负责产生时间，不参与过滤与分发；因此同一进程中可以同时存在多个时钟（例如多个任务图各自持有一个），它们的 `TickEvent.seq` 相互独立。

## 核心对象

| 对象 | 类型 | 职责 |
|------|------|------|
| `TickClock` | 类 | 后台线程时间源，按 `interval` 产生节拍并驱动根 ticker |
| `DEFAULT_TICK_INTERVAL` | 模块常量 | 默认基准周期，`1.0` 秒；`TaskGraph` / `TaskExecutor` 的运行入口以它为默认 `interval` |
| `_JOIN_TIMEOUT` | 模块常量 | `stop()` 等待后台线程退出的最大秒数，`5.0` 秒 |

## TickClock

```python
class TickClock:
    def __init__(
        self,
        interval: float,
        root: Ticker,
        *,
        name: str = "ticker",
    ) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def is_running(self) -> bool: ...
    def get_interval(self) -> float: ...
    def set_interval(self, interval: float) -> None: ...
```

| 参数 | 说明 |
|------|------|
| `interval` | 基准周期（秒），必须为正数，否则抛 `ConfigurationError` |
| `root` | 根 ticker，通常是包含若干 ticker 的 `TickHub`；也可以是单个 `Ticker` |
| `name` | 后台守护线程名称，默认 `"ticker"` |

根 ticker 自身的 `should_tick()` 同样参与过滤：若给根 ticker 设置 `tick_period=2`，时钟仍每 `interval` 秒产生一个 `TickEvent`，但只在奇数 `seq` 上调用根的 `on_tick()`。

## 生命周期

```mermaid
stateDiagram-v2
    [*] --> Created: __init__
    Created --> Running: start()
    Running --> Running: start()（线程已存活，不重复创建）
    Running --> Stopped: stop()
    Stopped --> Running: start()（创建新线程，seq 从 1 重新计数）
    Stopped --> [*]
```

| 方法 | 行为 |
|------|------|
| `start()` | 若 `is_running()` 为真则直接返回；否则在 `Condition` 保护下重置 `_stopped=False`，创建并启动 `daemon=True` 的后台线程 |
| `stop()` | 未启动时直接返回；否则置 `_stopped=True` 并 `notify_all()`，`join(timeout=5.0)`；线程仍存活时抛 `RuntimeStateError`；正常退出后把 `_thread` 置为 `None` |
| `is_running()` | `_thread is not None and _thread.is_alive()` |
| `get_interval()` | 在 `Condition` 保护下读取当前基准周期 |
| `set_interval(interval)` | 校验正数后在 `Condition` 保护下更新周期并 `notify_all()`；下一拍起生效并相对上一拍锚点重新计算计划时刻 |

> `stop()` 超时抛出的 `RuntimeStateError` 不会清空 `_thread`，因此可以再次调用 `stop()` 重试。若某拍在 `on_tick()` 中永久阻塞，`stop()` 会超时。

## 后台循环

```mermaid
sequenceDiagram
    autonumber
    participant Clock as TickClock._run
    participant Cond as Condition
    participant Root as 根 ticker

    Clock->>Clock: seq = 0<br/>prev_fire = time.monotonic()
    loop 每一拍
        Clock->>Cond: interval = 当前周期<br/>next_deadline = prev_fire + interval<br/>wait(timeout)
        Cond-->>Clock: 超时 / set_interval / stop 唤醒
        alt _stopped
            Clock-->>Clock: return，线程结束
        end
        Clock->>Clock: 重新读取 interval<br/>若 time.monotonic() < prev_fire + interval 则 continue
        Clock->>Clock: fired = monotonic()<br/>scheduled = prev_fire + interval
        Clock->>Clock: lateness = fired - scheduled<br/>skipped = int(lateness // interval)
        Clock->>Clock: prev_fire = scheduled + skipped * interval<br/>seq += 1
        Clock->>Clock: TickEvent(seq, fired_at, wall_time)
        Clock->>Root: should_tick(event)?
        alt 命中
            Clock->>Root: on_tick(event)
        else 未命中
            Clock->>Clock: 跳过本次分发
        end
    end
```

### 调度语义

| 行为 | 说明 |
|------|------|
| **首拍延迟一个周期** | `prev_fire` 在线程启动时初始化为当前 `monotonic()`，因此第一次触发发生在 `interval` 秒之后 |
| **计划时刻锚定** | 每拍目标时刻是 `prev_fire + interval`，不是「上一拍实际处理结束时间 + interval」 |
| **不追赶** | 若上一拍处理耗时超过周期，`lateness > 0`；时钟按完整的 `interval` 跳过积压的节拍，只把锚点推进到下一个计划时刻，不会连续补发 |
| **不足一个周期** | 只表现为本拍的实际触发稍晚；调度诊断字段不通过 `TickEvent` 暴露 |
| **动态调速** | `set_interval()` 唤醒等待中的线程；循环重新读取周期，未到新计划时刻则继续等待 |
| **内联执行** | 根 ticker 在时钟线程中同步执行；慢 ticker 会推迟后续节拍 |

> `TickEvent` 只保留 `seq`、`fired_at`、`wall_time` 三个字段；调度内部的 `interval`、计划时刻、跳拍数均封装在时钟内部，不对外暴露。

## 异常与停止

根 ticker 抛出异常时：

1. 时钟调用根的 `handle_exception(exception)`；
2. 若根为 `TickHub`，其内部已经把子 ticker 的异常隔离掉，通常不会把异常传到时钟；
3. 若 `handle_exception()` 自身再抛出，时钟用 `traceback.print_exception(fallback)` 打印回溯并**继续运行**，避免后台线程静默死亡导致永久停摆。

## 使用示例

```python
import time

from celestialflow.ticker import TickClock, TickEvent, TickHub, Ticker


class RecordingTicker(Ticker):
    """记录命中的节拍序号。"""

    def __init__(self) -> None:
        self.hits: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        self.hits.append(event.seq)


ticker = RecordingTicker()
hub = TickHub()
hub.add_ticker(ticker)

clock = TickClock(0.1, hub, name="demo-clock")
clock.start()
try:
    time.sleep(0.35)
finally:
    clock.stop()

print(clock.is_running())  # False
print(ticker.hits)         # 约 [1, 2, 3]
```

时钟也可以绕过 hub，直接驱动单个 ticker：

```python
from celestialflow.ticker import TickClock, TickEvent, Ticker


class OneShot(Ticker):
    def on_tick(self, event: TickEvent) -> None:
        print("tick", event.seq, event.wall_time)


clock = TickClock(0.1, OneShot())
clock.start()
time.sleep(0.15)
clock.stop()
```

## 注意事项

1. **唯一时间源**：时钟只产生时间；过滤与分发由 `Ticker` / `TickHub` 完成，不要把时钟塞进节拍树。
2. **守护线程**：后台线程 `daemon=True`，主程序退出时不会阻塞；正常收尾仍应显式 `stop()`。
3. **多时钟独立**：每个时钟维护自己的 `seq`，互不影响；同一进程可同时运行多个任务图的时钟。
4. **不要在 `on_tick` 中长时间阻塞**：根 ticker 在时钟线程中串行执行，阻塞会推迟所有后续节拍；需要异步处理时把工作写入队列，由独立消费者执行。
5. **重启重置序号**：`stop()` 后再 `start()` 会创建新线程，`seq` 从 `1` 重新开始。
