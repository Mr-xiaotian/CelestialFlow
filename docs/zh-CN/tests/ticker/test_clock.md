# tests/ticker/test_clock.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证 `celestialflow.ticker.TickClock` 的端到端时间驱动行为：周期触发与停止、直接驱动单个 ticker、根 ticker 的 `tick_period` 过滤、运行期调速、超时跳拍不补发、ticker 异常隔离、根处理器兜底失败仍存活，以及非正周期校验。

> 本文件是 ticker 区域中使用真实后台线程与真实时间的测试；所有周期都在 `0.01~0.02` 秒量级，唯一一次慢拍睡眠为 `0.1` 秒，并通过 `wait_until` / `assert_stays_true` 设置明确超时，整体应在数秒内完成。

## 核心测试对象

| 对象 | 来源 | 说明 |
|------|------|------|
| `TickClock(interval, root, *, name="ticker")` | `celestialflow.ticker` | 以 `time.monotonic()` 锚定计划时刻的后台节拍时钟，是节拍树唯一时间源 |
| `TickClock.start()` / `stop()` / `is_running()` | 同上 | 生命周期控制；首拍在一个周期后触发；`stop` 最多 `join` 5 秒 |
| `TickClock.get_interval()` / `set_interval(v)` | 同上 | 调速；`set_interval` 唤醒等待并重新锚定计划时刻 |
| `Ticker` / `TickHub` / `TickEvent` | `celestialflow.ticker` | 根 ticker、分发中心、节拍事件 |
| `ConfigurationError` | `celestialflow.runtime.util_errors` | 非正周期的预期异常 |
| `DEFAULT_TICK_INTERVAL` | `celestialflow.ticker` | 默认基准周期常量，当前为 `1.0` 秒（本文件未直接使用） |

## 关键辅助对象与函数

| 名称 | 用途 |
|------|------|
| `wait_until(cond, *, timeout=5.0, ...)` | 来自 `tests/conftest.py`，轮询等待后台线程产生预期事件；失败时 `pytest.fail` |
| `assert_stays_true(cond, *, duration=0.3, ...)` | 在一段时间内持续验证条件，用于确认“停止后不再触发” |
| `RecordingTicker` | 记录收到的全部 `TickEvent` 到 `events`，`tick_period` 使用基类默认 1 |
| `StallOnceTicker`（用例内局部类） | 首拍 `time.sleep(0.1)` 制造迟滞，之后记录每拍的 `fired_at` |
| `FailingTicker`（用例内局部类） | 每拍计数并抛 `RuntimeError`，`handle_exception` 收集异常 |
| `BadRoot`（用例内局部类） | `on_tick` 与 `handle_exception` 均抛异常，用于验证时钟的最后一层保护 |

## 测试覆盖矩阵

| 用例 | 覆盖目标 |
|------|---------|
| `test_clock_fires_periodically_and_stops` | 周期触发、`seq` 从 1 连续递增、停止后不再产生新节拍 |
| `test_clock_drives_single_ticker` | 绕过 hub 直接以单个 ticker 为根，首拍 `seq == 1` |
| `test_clock_honors_root_tick_period` | 根 ticker 自身的 `tick_period=2` 参与过滤，只收到奇数拍 |
| `test_clock_set_interval_takes_effect` | 30 秒周期下无事件，`set_interval(0.02)` 后立即触发 |
| `test_clock_does_not_catch_up_after_slow_tick` | 单拍耗时超过周期时跳过错拍，恢复后不补发积压节拍 |
| `test_clock_continues_after_ticker_exception` | hub 已隔离 ticker 异常时，时钟持续运行 |
| `test_clock_survives_failing_root_handler` | 根 ticker 连兜底都抛出时，时钟打印回溯并继续运行 |
| `test_clock_rejects_non_positive_interval` | 构造与 `set_interval` 的非正值均抛 `ConfigurationError` |

## 关键行为细节

### 周期触发与停止

```python
ticker = RecordingTicker()
hub = TickHub()
hub.add_ticker(ticker)
clock = TickClock(0.02, hub)

clock.start()
wait_until(lambda: len(ticker.events) >= 3, timeout=2.0)
clock.stop()

assert not clock.is_running()
assert [event.seq for event in ticker.events] == list(range(1, len(ticker.events) + 1))
```

- `start()` 仅在后台线程未存活时创建并启动 daemon 线程；首拍要等一个完整周期。
- `stop()` 置停止标志、`notify_all`、`join`（最长 5 秒），成功后把线程引用置空；未能退出则抛 `RuntimeStateError`（本文件未覆盖）。
- 停止后再观察 `0.1` 秒，事件数量保持不变，证明循环已退出而非短暂停顿。

### 根 ticker 与 hub

`TickClock` 的根可以是 `TickHub`，也可以是任意 `Ticker`。每拍先调用根的 `should_tick(event)`，命中才调用根的 `on_tick(event)`：

- `test_clock_drives_single_ticker` 直接把 `RecordingTicker` 作为根，验证不经过 hub 也能收到节拍。
- `test_clock_honors_root_tick_period` 把根 ticker 设为周期 2，断言所有 `event.seq % 2 == 1`。

### 运行期调速

```python
clock = TickClock(30.0, ticker)
clock.start()
assert ticker.events == []      # 30 秒周期，短时间内不应触发
clock.set_interval(0.02)
wait_until(lambda: len(ticker.events) >= 1, timeout=2.0)
```

`set_interval` 在条件变量保护下更新 `_interval` 并 `notify_all`；循环被唤醒后读取新周期，若已到点立即触发，否则重新等待。测试最后断言 `clock.get_interval() == 0.02`。

### 超时跳拍

`TickClock` 周期为 `0.01` 秒，`StallOnceTicker` 首拍睡眠 `0.1` 秒。循环计算：

```text
lateness = fired - scheduled
skipped  = int(lateness // interval)   # lateness > 0 时
prev_fire = scheduled + skipped * interval
```

恢复后时钟把计划时刻推进到当前时刻之后，不补发积压节拍。测试通过相邻 `fired_at` 的最小间隔 `> 0.001` 证明没有“恢复瞬间连续补发”的现象。

### 异常隔离与兜底

| 场景 | 行为 |
|------|------|
| ticker 在 hub 中抛异常 | hub 捕获后调用该 ticker 的 `handle_exception`，分发给其余 ticker 不受影响 |
| 根 ticker 的 `handle_exception` 再抛 | 时钟捕获后打印回溯并继续循环，不因线程静默死亡而永久停摆 |
| 根是 hub 且子 ticker 兜底再抛 | 由 hub 的 `handle_exception` 兜底（见 `test_hub.md`） |

`test_clock_continues_after_ticker_exception` 等待 `ticker.count >= 3 and len(ticker.errors) >= 3`，并断言 `clock.is_running()` 仍为真。

`test_clock_survives_failing_root_handler` 使用 `capsys` 等待标准错误中出现 `"also boom"`，同时断言时钟仍在运行。

```mermaid
sequenceDiagram
    participant C as TickClock
    participant R as 根 Ticker
    participant H as TickHub
    participant T as 子 Ticker

    C->>R: should_tick(event)
    C->>R: on_tick(event)
    R->>H: on_tick(event)
    H->>T: on_tick(event)
    T-->>H: raise RuntimeError
    H->>T: handle_exception(err)
    H-->>R: 返回
    Note over C: 循环继续
```

### 参数校验

- `TickClock(0.0, ticker)` 在构造时抛 `ConfigurationError`；`interval <= 0` 一律拒绝。
- `clock.set_interval(-1.0)` 同样抛 `ConfigurationError`，且不改变当前周期。

## 运行方式

```bash
# 全部执行
uv run pytest tests/ticker/test_clock.py -v

# 仅生命周期
uv run pytest tests/ticker/test_clock.py -k "fires or single or drives" -v

# 仅调速与跳拍
uv run pytest tests/ticker/test_clock.py -k "interval or catch_up" -v

# 仅异常隔离
uv run pytest tests/ticker/test_clock.py -k "exception or failing_root" -v
```

## 注意事项

- 所有后台线程都在 `try/finally` 中 `stop()`，避免用例失败后泄漏线程。
- 断言不依赖精确触发次数，只使用 `>=` 或“全部为奇数”这类稳定性质；超时统一由 `wait_until` 控制，避免固定 `sleep`。
- `assert_stays_true(duration=0.1)` 用于确认停止后不再触发；若机器调度导致误报，应调整实现而不是放宽断言。
- `TickClock.stop()` 对未启动（`_thread is None`）是空操作；对无法在 5 秒内退出的线程抛 `RuntimeStateError`。
- 相关实现见 `src/celestialflow/ticker/core_clock.py`，语义说明见 `docs/zh-CN/src/ticker/core_clock.md`。
