# src/celestialflow/ticker/core_event.py

> 📅 最后更新日期: 2026/11/26

`core_event.py` 定义 `TickEvent`：`TickClock` 每次触发时构造并交给根 ticker 的**不可变时序快照**。ticker 通过它读取当前拍序号与触发时刻。

## TickEvent

```python
@dataclass(frozen=True, slots=True)
class TickEvent:
    seq: int
    fired_at: float
    wall_time: float
```

| 字段 | 类型 | 单位 | 说明 |
|------|------|------|------|
| `seq` | `int` | — | 节拍序号，从 `1` 开始单调递增；`Ticker.should_tick()` 的过滤基准 |
| `fired_at` | `float` | monotonic 秒 | 实际触发时刻 |
| `wall_time` | `float` | Unix 秒 | 实际触发时刻的墙钟时间（`time.time()`） |

## 时间基准

```mermaid
flowchart LR
    M["time.monotonic()"] --> F["fired_at<br/>实际触发时刻"]
    W["time.time()"] --> T["wall_time<br/>墙钟时刻"]
    S["时钟内部 seq += 1"] --> E["TickEvent(seq, fired_at, wall_time)"]
    F --> E
    T --> E
```

- `fired_at` 基于 `time.monotonic()`，**不受系统墙钟调整（NTP、手动改时间）影响**；
- `wall_time` 仅用于对外展示或与业务时间对齐，不参与调度计算，可能回拨；
- 计划周期、计划时刻、跳拍数等调度细节封装在 `TickClock` 内部，不再通过 `TickEvent` 暴露。

## 与 `tick_period` 的关系

`seq` 是过滤的唯一基准。处理器看到 `seq=6`、`tick_period=5` 时，表示已经过去了 5 个基准周期（约 `5 × TickClock.interval` 秒）。

```text
TickClock.interval = 1.0
ticker.tick_period = 5

seq:     1    2    3    4    5    6    7 ...
ticker:  ✅   -    -    -    -    ✅   -  ...
```

## 使用示例

`TickEvent` 通常由 `TickClock` 创建；测试或手动驱动 ticker 时可以直接构造：

```python
from celestialflow.ticker import TickEvent

event = TickEvent(seq=6, fired_at=5.05, wall_time=1_700_000_000.0)

print(event.seq)        # 6
print(event.fired_at)   # 5.05
print(event.wall_time)  # 1700000000.0
```

在 ticker 中读取节拍信息：

```python
from celestialflow.ticker import TickEvent, Ticker


class WallClockMonitor(Ticker):
    tick_period = 10

    def on_tick(self, event: TickEvent) -> None:
        print(f"第 {event.seq} 拍，墙钟时间 {event.wall_time:.3f}")
```

## 注意事项

1. **不可变**：`frozen=True, slots=True`，ticker 不能修改事件字段；需要派生状态时请自行计算。
2. **`seq` 从 1 开始**：过滤公式 `(seq - 1) % tick_period == 0` 依赖这一点，第 1 拍必然命中。
3. **不是调度诊断对象**：`TickEvent` 只描述「这是第几拍、何时触发」；跳拍与漂移由时钟内部处理，不在此暴露。
4. **`wall_time` 可能回拨**：若宿主机调整了系统时间，`wall_time` 可能不单调；`seq`、`fired_at` 不受影响。
5. **多时钟独立**：不同 `TickClock` 产生的 `seq` 各自从 `1` 开始，不能跨时钟比较。
