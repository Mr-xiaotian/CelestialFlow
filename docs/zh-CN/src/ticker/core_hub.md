# src/celestialflow/ticker/core_hub.py

> 📅 最后更新日期: 2026/11/26

`core_hub.py` 定义 `TickHub`：节拍**分发中心**。它本身继承 `Ticker`，因此既可以被注册进上层 hub（接入更大范围的节拍），也可以把下层 hub 收进来。每一拍按各子 ticker 自己的 `tick_period` 过滤后转发。

`TickHub` 不持有时钟，也不产生节拍：时间由 [`core_clock.py`](./core_clock.md) 中的 `TickClock` 提供，并在装配层驱动整棵节拍树的根。因此 hub 可以在根与枝之间自由嵌套，只有时钟是唯一的时间源头。

## TickHub

```python
class TickHub(Ticker):
    def __init__(self) -> None: ...
    def add_ticker(self, ticker: Ticker) -> None: ...
    def remove_ticker(self, ticker: Ticker) -> None: ...
    def __contains__(self, ticker: object) -> bool: ...
    def find[T: Ticker](self, ticker_type: type[T]) -> T | None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
```

| 成员 | 说明 |
|------|------|
| `_tickers` | 当前子 ticker 元组，写时复制 |
| `_write_lock` | 写路径互斥锁 |
| `_started` | 本 hub 是否已启动 |
| `add_ticker(ticker)` | 校验 `tick_period` 与循环引用后追加；运行期加入会立即启动其资源 |
| `remove_ticker(ticker)` | 注销 ticker；运行期注销会立即释放其资源 |
| `__contains__(ticker)` | 判断是否**直接**注册在本 hub 上，不递归检查下层 hub |
| `find(ticker_type)` | 按「本层优先、再递归下层 hub」的顺序查找指定类型的 ticker |
| `on_tick(event)` | 按注册顺序把命中的节拍转发给子 ticker |

### 注册与注销

`add_ticker()` 依次执行：

1. `ensure_tick_period(ticker.tick_period)`：`tick_period` 必须 `>= 1`；
2. `_reject_cycle(ticker)`：拒绝会形成 hub 循环引用的注册；
3. 在 `_write_lock` 保护下检查是否已注册、读取 `_started`；
4. 若本 hub 已启动，先 `ticker.start()` 再发布，保证运行期加入的 ticker 在收到第一拍时已就绪；
5. 在 `_write_lock` 保护下用 `(*self._tickers, ticker)` 整体替换元组。

`remove_ticker()` 在锁内确认存在并移除，若本 hub 已启动则随后调用 `ticker.stop()`。

> 重复注册同一个实例会抛 `ConfigurationError("ticker is already registered")`；注销未注册的 ticker 会抛 `ConfigurationError("ticker is not registered")`。校验使用 `is`，即同一个对象。

### 循环检测

`_reject_cycle()` 只沿着**嵌套的 `TickHub`** 向下搜索：

- `ticker is self` → `ConfigurationError("cannot register a TickHub into itself")`；
- 若 `ticker` 不是 `TickHub`，直接通过（普通 ticker 不持有其他 hub，无法形成环）；
- 否则用栈做 DFS，遍历该 hub 内部的所有嵌套 hub；若遇到 `self`，抛
  `ConfigurationError("cyclic TickHub registration detected: ...")`。

这样可以避免 A → B → A 的 hub 环在分发时无限递归。

### 写时复制

```mermaid
flowchart LR
    subgraph Writer["写路径 add_ticker / remove_ticker"]
        W1["ensure_tick_period"] --> W2["_reject_cycle"] --> W3["加 _write_lock"]
        W3 --> W4["_tickers = 新元组<br/>整体替换引用"]
    end

    subgraph Reader["读路径 on_tick / find / __contains__"]
        R1["_snapshot()<br/>直接返回当前元组"] --> R2["遍历不可变元组"]
    end

    W4 -.->|新元组| R1
```

- 元组不可变，写入方整体替换引用；
- 读路径 `_snapshot()` 不加锁、不拷贝；
- 因此分发过程中增删 ticker 不会破坏当前迭代，迭代方看到的永远是某一个完整版本。

### 查询

`find(ticker_type)` 先在**本层**直接注册的 ticker 中按注册顺序查找，命中即返回；未命中时再按注册顺序递归进入嵌套 hub。因此越靠近调用方的注册越优先。匹配使用 `isinstance`，子类实例同样会命中。

```python
hub = TickHub()
hub.add_ticker(metrics_ticker)      # 自定义 Ticker 子类
found = hub.find(MetricsTicker)     # 返回 metrics_ticker；未找到返回 None
```

### 生命周期

| 方法 | 行为 |
|------|------|
| `start()` | 幂等；若某个 ticker 的 `start()` 抛异常，按逆序回滚已启动的 ticker（`stop()` 异常被抑制），重置 `_started=False`，再重新抛出原异常；尚未启动的 ticker 不会被处理 |
| `stop()` | 幂等；按注册顺序的**逆序**停止所有 ticker；单个 `stop()` 抛出的异常不会中断其余 ticker 的回收，全部处理完后若存在异常则汇总为 `ExceptionGroup("failed to stop tickers", ...)` 抛出 |

> `start()` 会先把 `_started` 置为 `True` 再逐个启动，因此启动过程中通过 `add_ticker()` 加入的 ticker 也会被立即启动。若启动失败，`_started` 会回滚为 `False`。

### 分发与异常隔离

```mermaid
flowchart TD
    A["on_tick(event)"] --> B["snapshot = _snapshot()"]
    B --> C{"还有 ticker?"}
    C -->|是| D{"ticker.should_tick(event)?"}
    D -->|否| C
    D -->|是| E["try: ticker.on_tick(event)"]
    E -->|正常| C
    E -->|抛异常| F["ticker.handle_exception(exception)"]
    F -->|正常| C
    F -->|再抛异常| G["self.handle_exception(fallback)"]
    G -->|正常| C
    G -->|再抛异常| H["异常向父 hub / 时钟传播"]
    C -->|否| I["结束"]
```

| 场景 | 结果 |
|------|------|
| 某个子 ticker `on_tick()` 抛异常 | 调用该 ticker 自己的 `handle_exception()`，其余 ticker 继续 |
| 该 ticker 的 `handle_exception()` 也抛异常 | 交给**本 hub** 的 `handle_exception()` 兜底 |
| 本 hub 的 `handle_exception()` 也抛异常 | 异常逃出 `TickHub.on_tick()`，由父 hub 或 `TickClock` 继续兜底 |
| `TickHub` 嵌套在另一个 hub 中 | 父 hub 捕获并调用本 hub 的 `handle_exception()` 兜底 |

### 嵌套与整体缩放

`TickHub` 继承 `Ticker.tick_period`（默认 `1`）。父级在调用子 hub 的 `on_tick()` 前同样会执行 `should_tick()`，因此给一个子 hub 设置 `tick_period` 可以**整体降低其子树的触发频率**：

```text
TickClock(interval=1.0)
└── root Hub (tick_period=1)
    ├── ticker A (tick_period=1)   → 1 秒
    └── sub Hub (tick_period=5)     → 每 5 秒进入一次
        ├── ticker B (tick_period=1) → 实际 5 秒
        └── ticker C (tick_period=2) → 实际 10 秒
```

## 使用示例

下面的示例直接调用 `on_tick()`，验证按 `tick_period` 过滤与嵌套 hub 的行为：

```python
from celestialflow.ticker import TickEvent, TickHub, Ticker


class Collector(Ticker):
    def __init__(self, name: str, tick_period: int = 1) -> None:
        self.name = name
        self.tick_period = tick_period
        self.hits: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        self.hits.append(event.seq)


def make_event(seq: int) -> TickEvent:
    return TickEvent(seq=seq, fired_at=float(seq - 1), wall_time=0.0)


every = Collector("every", tick_period=1)
every_other = Collector("every-other", tick_period=2)

root = TickHub()
root.add_ticker(every)
root.add_ticker(every_other)

for seq in range(1, 7):
    root.on_tick(make_event(seq))

print(every.hits)        # [1, 2, 3, 4, 5, 6]
print(every_other.hits)  # [1, 3, 5]
```

嵌套 hub 与 `find()`：

```python
from celestialflow.ticker import TickEvent, TickHub, Ticker


class Leaf(Ticker):
    def on_tick(self, event: TickEvent) -> None:
        print("leaf", event.seq)


leaf = Leaf()
sub = TickHub()
sub.add_ticker(leaf)

root = TickHub()
root.add_ticker(sub)

root.on_tick(TickEvent(seq=1, fired_at=0.0, wall_time=0.0))  # leaf 1
print(root.find(Leaf) is leaf)  # True
print(sub in root)              # True
```

循环引用会被拒绝：

```python
from celestialflow.runtime.util_errors import ConfigurationError
from celestialflow.ticker import TickHub

outer = TickHub()
inner = TickHub()
outer.add_ticker(inner)

try:
    inner.add_ticker(outer)
except ConfigurationError as exc:
    print(exc)
# cyclic TickHub registration detected: ...
```

## 注意事项

1. **注册顺序即执行顺序**：同一拍内命中的 ticker 按 `add_ticker()` 顺序串行执行。
2. **异常不会中断其余 ticker**：单个 ticker 的 `on_tick()` 失败只影响它自己；兜底失败才会逃出本层。
3. **`handle_exception()` 不应再抛**：若它自身抛异常，会逃出当前 hub，虽然父级 / 时钟还有兜底，但会丢失当前拍剩余 ticker 的分发。
4. **循环检测只看 hub**：普通 ticker 即使内部持有 hub 引用也不会被检测；避免在自定义 ticker 中反向驱动父 hub。
5. **写时复制适合读多写少**：运行期频繁增删会产生新元组，但不会阻塞正在进行的读取。
6. **`find()` 只返回第一个匹配**：本层优先于嵌套层；需要全部匹配时自行遍历 `_snapshot()` 或分层查找。
