# src/celestialflow/ticker/core_ticker.py

> 📅 最后更新日期: 2026/11/26

`core_ticker.py` 定义 `Ticker`：节拍树的**定时器叶子**，以及模块级校验函数 `ensure_tick_period()`。

`Ticker` 本身不产生节拍，也不持有线程。时间由 [`core_clock.py`](./core_clock.md) 中的 `TickClock` 产生，经 [`core_hub.py`](./core_hub.md) 中的 `TickHub` 逐层分发。`Ticker` 只声明两件事：

1. **每隔多少拍关心一次**（`tick_period`）；
2. **收到节拍时做什么**（`on_tick()`）。

## Ticker

```python
class Ticker:
    tick_period: int = 1

    def should_tick(self, event: TickEvent) -> bool: ...
    def set_tick_period(self, tick_period: int) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def handle_exception(self, exception: Exception) -> None: ...
```

| 成员 | 说明 |
|------|------|
| `tick_period` | 类属性，默认 `1`（每拍触发）。`TickHub` 在分发前依据它过滤，实现方无需自行计数 |
| `should_tick(event)` | 过滤公式：`(event.seq - 1) % self.tick_period == 0` |
| `set_tick_period(tick_period)` | 设置新的拍数，下一拍起生效；小于 `1` 时抛 `ConfigurationError` |
| `on_tick(event)` | 节拍回调，默认空实现；子类通常只覆写它 |
| `start()` | 获取并启动本 ticker 持有的资源；默认空实现，必须幂等 |
| `stop()` | 释放并关闭本 ticker 持有的资源；默认空实现，必须幂等 |
| `handle_exception(exception)` | 节拍回调抛异常时的处理，默认 `traceback.print_exception()` 打印到标准错误 |

### 过滤公式

```text
命中条件：(seq - 1) % tick_period == 0
```

| `tick_period` | 命中的 `seq` | 实际周期（时钟 `interval = 1.0`） |
|:-------------:|:------------:|:--------------------------------:|
| 1 | 1, 2, 3, 4, 5, 6, … | 1 秒 |
| 2 | 1, 3, 5, 7, 9, … | 2 秒 |
| 3 | 1, 4, 7, 10, … | 3 秒 |
| 5 | 1, 6, 11, 16, … | 5 秒 |

> 第 1 拍始终命中，因此 ticker 不需要额外等待一个完整周期才开始工作；相位锚点固定为 `seq == 1`。

### 运行期调速

`TickHub` / `TickClock` 在分发前重新读取 `tick_period`，修改无需重启时钟即可生效：

```python
ticker.set_tick_period(5)   # 下一拍起生效
```

由于过滤仍以 `seq` 为基准，修改后相位会重新锚定到 `seq == 1`。例如从 `tick_period=3` 改为 `5`，后续命中变为 `1, 6, 11, …`，而不是从当前序号继续累加。

> 也可以直接给 `tick_period` 赋值，但这样不会触发校验；若赋值为 `0`，`should_tick()` 会因取模除零抛 `ZeroDivisionError`。建议始终使用 `set_tick_period()`。

### 资源生命周期

`start()` / `stop()` 是**资源钩子**，不是节拍启停：

- `TickHub.start()` 在启动时分按注册顺序调用子 ticker 的 `start()`；
- `TickHub.stop()` 在停止时按注册顺序的**逆序**调用子 ticker 的 `stop()`；
- 需要 HTTP 会话、文件句柄等资源的 ticker 应覆写这两个方法，并保证幂等；
- `start()` 失败时应不残留半初始化状态，`TickHub` 会回滚已启动的 ticker 并重新抛出异常。

### 异常处理契约

| 场景 | 行为 |
|------|------|
| `on_tick()` 抛异常（ticker 在 hub 内） | 由所属 `TickHub` 捕获后调用该 ticker 的 `handle_exception()` |
| `on_tick()` 抛异常（ticker 是时钟根） | 由 `TickClock` 捕获后调用该 ticker 的 `handle_exception()` |
| `handle_exception()` 自身再抛（ticker 在 hub 内） | 异常交给所属 hub 的 `handle_exception()` 兜底 |
| `handle_exception()` 自身再抛（ticker 是时钟根） | `TickClock` 打印回溯并继续运行，不会终止时钟 |
| 默认实现 | `traceback.print_exception(exception)`，不终止分发 |

需要收集而不是打印异常时，覆写 `handle_exception()` 即可：

```python
from celestialflow.ticker import Ticker


class CollectingTicker(Ticker):
    def __init__(self) -> None:
        self.errors: list[Exception] = []

    def handle_exception(self, exception: Exception) -> None:
        self.errors.append(exception)
```

## ensure_tick_period

```python
def ensure_tick_period(tick_period: int) -> None: ...
```

校验 `tick_period >= 1`，否则抛出：

```text
ConfigurationError: tick_period must be a positive integer, got <value>
```

调用方：

- `Ticker.set_tick_period()`：写入前校验；
- `TickHub.add_ticker()`：注册子 ticker 时校验。

> 该函数仅供本包内部使用，未被 `celestialflow.ticker.__init__` 再导出。自定义装配代码如确需复用，应从 `celestialflow.ticker.core_ticker` 直接导入。

## 使用示例

下面的示例不启动后台线程，直接验证 `should_tick()` 与运行期调速：

```python
from celestialflow.ticker import TickEvent, Ticker


class RecordingTicker(Ticker):
    tick_period = 3

    def __init__(self) -> None:
        self.hits: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        self.hits.append(event.seq)


def make_event(seq: int) -> TickEvent:
    return TickEvent(seq=seq, fired_at=float(seq - 1), wall_time=0.0)


ticker = RecordingTicker()
for seq in range(1, 8):
    event = make_event(seq)
    if ticker.should_tick(event):
        ticker.on_tick(event)

print(ticker.hits)  # [1, 4, 7]

ticker.set_tick_period(2)
print([seq for seq in range(1, 7) if ticker.should_tick(make_event(seq))])
# [1, 3, 5]
```

覆写资源钩子以管理外部连接：

```python
from celestialflow.ticker import TickEvent, Ticker


class SessionTicker(Ticker):
    def __init__(self) -> None:
        self._session = None

    def start(self) -> None:
        if self._session is None:
            self._session = object()  # 替换为真实连接

    def stop(self) -> None:
        self._session = None

    def on_tick(self, event: TickEvent) -> None:
        if self._session is not None:
            ...
```

## 注意事项

1. **ticker 不产生时间**：只声明频率与回调；首次触发、跳拍等调度行为由 `TickClock` 负责。
2. **tick_period 是拍数而非秒数**：实际秒数 = `TickClock.interval × tick_period`。
3. **调速立即生效**：分发路径每拍重新读取属性，不需要重启时钟。
4. **异常不吞没**：默认只打印；若需要上报或统计，请覆写 `handle_exception()`，并注意不要让该回调自身再抛异常。
5. **基类回调都是空实现**：继承 `Ticker` 后通常只需覆写 `on_tick()`；有资源时再覆写 `start()` / `stop()`。
