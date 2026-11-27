# tests/ticker/test_hub.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证 `celestialflow.ticker.TickHub` 的分发、查询、注册校验与生命周期语义：

- 同一拍向全部已注册 ticker 扇出，各 ticker 按自身 `tick_period` 独立过滤；
- 运行期 `set_tick_period` 立即影响后续分发；
- 嵌套 hub 逐层过滤后把节拍送达下层 ticker；
- `find` 优先本层、再递归嵌套 hub，`in` 只判断直接注册；
- 拒绝自身注册、循环引用、重复注册与非法 `tick_period`；
- 启动按注册顺序、停止按逆序，启动失败回滚，停止失败聚合为 `ExceptionGroup`；
- 运行期增删 ticker 时立即启动 / 释放其资源。

## 核心测试对象

| 对象 | 来源 | 说明 |
|------|------|------|
| `TickHub` | `celestialflow.ticker` | `Ticker` 子类，持有子 ticker 元组并以写时复制更新 |
| `TickHub.add_ticker(ticker)` | 同上 | 校验周期、循环引用、重复注册后追加；hub 已启动时先 `ticker.start()` |
| `TickHub.remove_ticker(ticker)` | 同上 | 注销；hub 已启动时立即 `ticker.stop()`；未注册抛 `ConfigurationError` |
| `TickHub.on_tick(event)` | 同上 | 遍历快照，过滤后调用 `on_tick`，异常交给该 ticker 的 `handle_exception`，再抛则由 hub 兜底 |
| `TickHub.find(type)` | 同上 | 先本层、再按注册顺序递归嵌套 hub，`isinstance` 匹配 |
| `TickHub.__contains__` | 同上 | 只判断直接注册，不递归 |
| `TickHub.start()` / `stop()` | 同上 | 幂等生命周期；启动失败逆序回滚，停止失败汇总为 `ExceptionGroup` |
| `Ticker` | `celestialflow.ticker` | 定时器基类，`tick_period` 默认 1 |
| `ConfigurationError` | `celestialflow.runtime.util_errors` | 注册 / 注销非法时的预期异常 |

## 关键假对象与辅助函数

| 名称 | 用途 |
|------|------|
| `make_event(seq)` | 构造 `seq` 指定、`fired_at` / `wall_time` 均等于 `float(seq)` 的 `TickEvent` |
| `RecordingTicker(tick_period=1)` | 在 `__init__` 中直接赋值 `self.tick_period`（不经 `set_tick_period`），把命中的 `event.seq` 追加到 `seqs` |
| `LifecycleTicker(log, name, *, fail_on_start=False, fail_on_stop=False)` | 记录 `start:name` / `stop:name`，可按需在启动或停止时抛 `RuntimeError`，用于验证生命周期顺序与回滚 |
| `FailingTicker`（用例内局部类） | `on_tick` 抛 `RuntimeError("boom")`，覆写 `handle_exception` 收集异常 |
| `BadTicker` / `RecordingHub`（用例内局部类） | ticker 的回调与兜底均抛异常；hub 覆写 `handle_exception` 收集兜底异常 |
| `SpecialTicker`（用例内局部类） | `RecordingTicker` 子类，用于验证 `find` 的 `isinstance` 匹配 |

## 测试覆盖矩阵

| 分组 | 用例 | 覆盖目标 |
|------|------|---------|
| 分发 | `test_hub_fans_out_to_all_tickers` | 两个 ticker 单拍都收到 `seq == 1` |
| 分发 | `test_hub_filters_by_tick_period` | 周期 1 与 2 分别命中 `[1,2,3,4,5]` / `[1,3,5]` |
| 分发 | `test_hub_picks_up_runtime_tick_period_change` | 运行中改为周期 3 后累计命中 `[1,2,3,4,7]` |
| 分发 | `test_hub_forwards_to_nested_hub` | 外层 hub → 周期 2 的内层 hub → 周期 3 的 ticker，命中 `[1,7]` |
| 分发 | `test_hub_isolates_ticker_exceptions` | 失败 ticker 的异常被自身收集，后续 ticker 仍收到该拍 |
| 分发 | `test_hub_backstops_ticker_exception` | ticker 的 `handle_exception` 再抛时由 hub 兜底，后续 ticker 不受影响 |
| 查询 | `test_hub_find_returns_direct_ticker` | 返回本层直接注册的匹配 ticker |
| 查询 | `test_hub_find_recurses_into_nested_hub` | 本层未命中时递归进入嵌套 hub |
| 查询 | `test_hub_find_prefers_direct_registration` | 本层直接注册优先于嵌套 hub 中的匹配项 |
| 查询 | `test_hub_find_matches_subclass` | `find(Ticker)` 命中 `RecordingTicker` 子类 |
| 查询 | `test_hub_find_returns_none_when_missing` | 无匹配返回 `None` |
| 查询 | `test_hub_contains_reports_direct_registration` | `in` 只判断直接注册，不递归嵌套 hub |
| 注册 | `test_hub_rejects_self_registration` | `hub.add_ticker(hub)` 抛 `ConfigurationError` |
| 注册 | `test_hub_rejects_cycle_registration` | `a → b` 后 `b.add_ticker(a)` 抛 `ConfigurationError` |
| 注册 | `test_hub_rejects_duplicate_registration` | 同一 ticker 重复注册抛 `ConfigurationError` |
| 注册 | `test_hub_rejects_invalid_tick_period` | 注册 `tick_period=0` 的 ticker 抛 `ConfigurationError` |
| 注册 | `test_hub_remove_ticker` | 注销后不再分发，且可重新注册 |
| 注册 | `test_hub_remove_unknown_ticker_raises` | 注销未注册 ticker 抛 `ConfigurationError` |
| 生命周期 | `test_hub_starts_in_order_and_stops_in_reverse` | 启动顺序 `a,b`，停止顺序 `b,a` |
| 生命周期 | `test_hub_start_and_stop_are_idempotent` | 重复启动 / 停止不重复触碰资源 |
| 生命周期 | `test_hub_rolls_back_started_tickers_on_start_failure` | `b` 启动失败时逆序回滚已启动的 `a`，不启动 `c` |
| 生命周期 | `test_hub_start_retry_after_failure_starts_all_tickers` | 启动失败后再次启动会重新尝试全部 ticker |
| 生命周期 | `test_hub_stop_aggregates_failures_and_keeps_stopping` | 单 ticker 停止失败不中断其余回收，最终抛 `ExceptionGroup` |
| 生命周期 | `test_hub_add_ticker_while_started_starts_resources` | 运行期加入的 ticker 立即启动资源 |
| 生命周期 | `test_hub_remove_ticker_while_started_stops_resources` | 运行期摘除的 ticker 立即释放资源 |

## 关键行为细节

### 分发与过滤

`TickHub.on_tick` 遍历 `_snapshot()`（当前 ticker 元组的引用），对每个 ticker 先调用 `should_tick(event)`，命中才调用 `on_tick(event)`。周期语义完全由 `Ticker` 提供：

```text
should_tick(event) == (event.seq - 1) % tick_period == 0
```

因此第 1 拍对任何合法周期都命中。`test_hub_filters_by_tick_period` 投递 `seq = 1..5`：

| ticker | `tick_period` | 命中序列 |
|--------|:-------------:|----------|
| `every` | 1 | 1, 2, 3, 4, 5 |
| `every_other` | 2 | 1, 3, 5 |

### 运行期调整

先以周期 1 投递 `1..3`，ticker 记录 `[1,2,3]`；随后 `ticker.set_tick_period(3)`，再投递 `4..9`。过滤公式使 `4` 与 `7` 命中，最终 `seqs == [1, 2, 3, 4, 7]`。

### 嵌套 hub

`test_hub_forwards_to_nested_hub` 构造三层：

```text
outer(period=1) → inner(period=2) → ticker(period=3)
```

外层每拍都转发；内层按 `(seq-1) % 2 == 0` 命中 `1,3,5,7,9`；ticker 再按 `(seq-1) % 3 == 0` 过滤，只有 `1` 与 `7` 同时满足两者（周期复合等价于 `lcm(2,3)=6`）。

```mermaid
flowchart LR
    E[TickEvent] --> H[TickHub.on_tick]
    H --> S["_snapshot() 元组"]
    S --> F1{ticker.should_tick?}
    F1 -- 否 --> N[跳过]
    F1 -- 是 --> O[ticker.on_tick]
    O -- 抛异常 --> X[ticker.handle_exception]
    X -- 再抛 --> Y[hub.handle_exception 兜底]
```

### 查询语义

- **`find`**：先扫描本层，命中即返回；未命中再按注册顺序递归进入嵌套 hub，因此越靠近调用方的注册越优先；匹配使用 `isinstance`，子类实例同样命中；全树无匹配返回 `None`。
- **`in`**：只比较本层元组中的对象身份，不递归嵌套 hub。测试中 ticker 注册在内层，`ticker in inner` 为真、`ticker not in outer` 为真、`inner in outer` 为真。

### 注册校验

- **非法周期**：`add_ticker` 先调用 `ensure_tick_period(ticker.tick_period)`，`tick_period < 1` 直接抛 `ConfigurationError`。
- **自身注册**：`ticker is self` 时抛 `ConfigurationError("cannot register a TickHub into itself")`。
- **循环引用**：仅当待注册对象是 `TickHub` 时做深度遍历。测试先建立 `a → b`，再尝试 `b → a`；从待注册的 `a` 出发遍历其后代（含 `b`），发现 `self`（即 `b`）已在链中，说明会成环。遍历使用 `seen` 集合避免重复访问。
- **重复注册**：按对象身份检查，已注册则抛 `ConfigurationError("ticker is already registered")`。

### 生命周期

| 场景 | 行为 |
|------|------|
| `start()` | 幂等；按注册顺序逐个 `ticker.start()`；任一失败则逆序 `stop()` 已启动项（异常被 `suppress`），重置启动标志后重抛原异常 |
| `stop()` | 幂等；按注册逆序逐个 `ticker.stop()`；单个失败不中断其余回收，全部完成后把异常汇总为 `ExceptionGroup("failed to stop tickers", ...)` 抛出 |
| 启动后 `add_ticker` | 先启动新 ticker 的资源，再发布到元组 |
| 启动后 `remove_ticker` | 先从元组摘除，再停止其资源 |

`test_hub_start_retry_after_failure_starts_all_tickers` 在首次启动失败后把 `failing._fail_on_start` 改回 `False`，再次 `start()` 会重新遍历全部 ticker，日志为 `["start:a", "stop:a", "start:a", "start:b"]`。

## 运行方式

```bash
# 全部执行
uv run pytest tests/ticker/test_hub.py -v

# 仅分发与过滤
uv run pytest tests/ticker/test_hub.py -k "fans_out or filters or runtime or nested" -v

# 仅查询
uv run pytest tests/ticker/test_hub.py -k "find or contains" -v

# 仅注册校验
uv run pytest tests/ticker/test_hub.py -k "rejects or remove" -v

# 仅生命周期
uv run pytest tests/ticker/test_hub.py -k "start or stop or while_started" -v
```

## 注意事项

- 所有用例直接调用 `hub.on_tick(...)`，不启动后台线程，执行时间在毫秒级。
- `RecordingTicker` 在 `__init__` 中直接写 `self.tick_period`，绕过了 `set_tick_period` 的校验；因此 `tick_period=0` 能被构造出来，用于验证 `add_ticker` 的注册期校验。
- 写时复制设计未在本文件直接断言并发安全，只通过注册 / 分发行为间接覆盖。
- `LifecycleTicker` 不覆写 `tick_period`，使用基类默认值 1；其 `start` / `stop` 覆写只记录日志或抛异常，不持有真实资源。
- 相关实现见 `src/celestialflow/ticker/core_hub.py`，语义说明见 `docs/zh-CN/src/ticker/core_hub.md`。
