# tests/assembly/test_run.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证 `celestialflow.assembly.core_run` 的两个运行期资源上下文管理器——`run_reporting_resources` 与 `run_local_resources`——的资源装配、启动顺序与逆序回收语义：

- 进入上下文时启动观察者、ticker 资源与时钟，退出时按 `clock.stop()` → `tickers.stop()` → `observers.stop()` 回收；
- 本地入口内部创建 `MetricsObserver`，并装配 `LifecycleObserver` / `LogObserver`；
- 上报入口额外创建 `PushObserver`，并向传入的 `TickHub` 注册 `SnapshotTicker` / `InjectionTicker`；
- `log_level` 经 `normalize_log_level` 规范化，非法级别抛 `InvalidOptionError`；
- 上下文体内抛异常时，异常向外传播且资源仍被回收。

> 当前实现不再产出 `db_path`（`yield None`），旧的多个装配入口已合并为上表的两个上下文管理器。

## 核心测试对象

| 对象 | 来源 | 说明 |
|------|------|------|
| `run_reporting_resources(observers, tickers, injection_target, *, log_level, interval, report)` | `celestialflow.assembly.core_run` | 带远程上报的运行期资源入口 |
| `run_local_resources(observers, tickers, *, log_level, interval)` | `celestialflow.assembly.core_run` | 本地运行期资源入口（节点独立运行 / 未启用上报） |
| `MetricsObserver` / `ObserverHub` | `celestialflow.observer` | 指标写模型与观察者容器 |
| `LifecycleObserver` / `LogObserver` | `celestialflow.persist` | 持久化观察者 |
| `PushObserver` / `SnapshotTicker` / `InjectionTicker` / `InjectionTarget` | `celestialflow.reporter` | 上报观察者、周期快照与任务注入 ticker |
| `TickClock` / `TickHub` / `Ticker` / `TickEvent` | `celestialflow.ticker` | 时钟、节拍 hub 与叶子 ticker |
| `ReportConfig` / `DEFAULT_REPORT_URL` | `celestialflow.runtime.core_config` | 上报配置与默认地址 |
| `InvalidOptionError` | `celestialflow.runtime.util_errors` | 非法 `log_level` 的预期异常 |

## 关键 fixture 与替身

| 名称 | 类型 | 用途 |
|------|------|------|
| `tmp_path` + `monkeypatch.chdir(tmp_path)` | pytest 内建 | 把工作目录切到临时目录，使 lifecycle sqlite 文件落在临时路径 |
| `ObserverHub._snapshot()` | 被测库内部接口 | 读取当前已注册观察者元组，用于断言数量、类型与注册内容 |
| `_InjectionTarget` | 测试内替身 | 满足 `InjectionTarget` 协议的最小实现，`inject_tasks` / `inject_terminations` 均为空操作 |
| `_LoggingTicker` | 测试内 `Ticker` 子类 | 在 `start()` / `stop()` 中向共享列表写入 `<name>-start` / `<name>-stop` |
| `_RecordingLifecycleObserver` / `_RecordingLogObserver` | 测试内子类 | 覆写 `stop()`，在调用 `super().stop()` 后向 `stopped` 追加 `'lifecycle'` / `'log'` |
| `_RecordingPushObserver` | 测试内子类 | 覆写 `__init__` / `stop()`，记录 `'push'` / `'push-stop'` 与实际 `base_url` |
| `_RecordingClock` | 测试内 `TickClock` 子类 | 记录 `'clock-start'` / `'clock-stop'` |
| `monkeypatch.setattr(core_run, ...)` | pytest 内建 | 替换 `core_run` 模块命名空间中的 `LifecycleObserver` / `LogObserver` / `PushObserver` / `TickClock` |

## 测试覆盖矩阵

### `TestTickResources` — 本地节拍资源（2 个用例）

| 用例 | 覆盖目标 |
|------|---------|
| `test_starts_tickers_before_clock_and_stops_in_reverse` | 先启动 hub 内的 ticker，再启动时钟；退出时先停钟，再停 ticker |
| `test_add_ticker_while_running_starts_it` | 运行期向已启动的 `TickHub` 添加 ticker 时立即调用其 `start()`，退出时被回收 |

### `TestReportingResources` — 上报入口（9 个用例）

| 用例 | 覆盖目标 |
|------|---------|
| `test_registers_observers` | 进入时注册 4 个观察者：指标 + lifecycle + log + `PushObserver` |
| `test_registers_report_tickers` | 向传入的 `TickHub` 注册 `SnapshotTicker` 与 `InjectionTicker`，可用 `find()` 取回 |
| `test_tick_resources_stop_before_observers` | 事件顺序为 `push` → `ticker-start` → `clock-start` → `clock-stop` → `ticker-stop` → `push-stop` |
| `test_stops_persistence_on_exit` | 退出时 lifecycle / log 均被 `stop()` |
| `test_cleans_up_when_body_raises` | 上下文体抛 `RuntimeError` 时异常向外传播，持久化观察者仍被回收 |
| `test_uses_report_url_for_push_observer` | `PushObserver` 使用 `ReportConfig.url`，退出时被停止 |
| `test_uses_default_url_when_report_has_no_url` | `ReportConfig()` 使用 `DEFAULT_REPORT_URL` 构造 `PushObserver` |
| `test_log_level_argument` | `log_level='error'` 规范化为 `'ERROR'` 并写入 `LogObserver.log_level` |
| `test_rejects_invalid_log_level` | 非法级别（`'VERBOSE'`）在进入上下文时抛 `InvalidOptionError` |

### `TestLocalResources` — 本地入口（4 个用例）

| 用例 | 覆盖目标 |
|------|---------|
| `test_registers_metrics_and_persistence` | 内部创建 `MetricsObserver`，连同 lifecycle / log 共 3 个观察者 |
| `test_log_level_argument` | `LogObserver.log_level` 来自 `log_level` 参数并规范化为大写 |
| `test_rejects_invalid_log_level` | 非法级别抛 `InvalidOptionError` |
| `test_stops_persistence_on_exit` | 退出时 lifecycle / log 都被停止 |

## 关键行为细节

### 资源注册与启停顺序

上报入口的注册顺序固定为：

1. `MetricsObserver`（入口内部创建）
2. `LifecycleObserver`
3. `LogObserver`
4. `PushObserver`

随后向 `tickers` 注册 `SnapshotTicker` 与 `InjectionTicker`，最后创建 `TickClock(interval, tickers)`。

```mermaid
sequenceDiagram
    participant Ctx as 上下文管理器
    participant Obs as ObserverHub
    participant Tick as TickHub
    participant Clock as TickClock

    Note over Ctx: 注册 metrics/lifecycle/log/push
    Note over Ctx: 注册 SnapshotTicker / InjectionTicker
    Ctx->>Obs: start()
    Ctx->>Tick: start()
    Ctx->>Clock: start()
    Note over Ctx: yield None
    Note over Ctx: 上下文体执行 / 抛异常
    Ctx->>Clock: stop()
    Ctx->>Tick: stop()
    Ctx->>Obs: stop()
```

- 启动顺序为“观察者 → ticker → 时钟”，保证第一拍到达时上报通道与各 ticker 均已就绪。
- 退出顺序为“时钟 → ticker → 观察者”，避免推送通道关闭后仍有快照入队。
- `test_tick_resources_stop_before_observers` 通过替换 `PushObserver` 与 `TickClock`，断言完整事件序列。

### `log_level` 规范化

两个入口都在最前面调用 `normalize_log_level(log_level)`：去空白并转大写，非法值抛 `InvalidOptionError`。因此 `log_level='error'` 最终写入 `LogObserver.log_level == 'ERROR'`。

### 上报配置分支

| `report` 取值 | 创建的推送资源 |
|---------------|----------------|
| `ReportConfig()` | `PushObserver(..., DEFAULT_REPORT_URL, metrics)` + `SnapshotTicker` + `InjectionTicker` |
| `ReportConfig(url=...)` | 同上，`base_url` 使用显式地址 |

测试通过替换 `core_run.PushObserver` 为记录子类来观测构造调用与实际 URL，不会发出真实 HTTP 请求；`PushObserver` 内部创建的会话在其 `stop()` 时关闭。`SnapshotTicker` 负责周期快照，`InjectionTicker` 负责轮询注入任务与终止符；终态快照由 `PushObserver` 在 `GraphEndEvent` 时补推。

### 上下文返回值

两个入口均 `yield None`，不再返回 lifecycle 数据库路径。若需要路径，应在观察者 hub 中查找 `LifecycleObserver` 并读取其 `db_path`。

## 运行方式

```bash
# 全部执行
uv run pytest tests/assembly/test_run.py -v

# 仅上报入口
uv run pytest tests/assembly/test_run.py -k "TestReportingResources" -v

# 仅本地入口
uv run pytest tests/assembly/test_run.py -k "TestLocalResources" -v

# 仅节拍资源
uv run pytest tests/assembly/test_run.py -k "TestTickResources" -v
```

## 注意事项

- 测试不启动真实任务图，只验证资源装配与生命周期；注入目标使用 `_InjectionTarget` 空实现。
- 所有替换都打在 `core_run` 模块命名空间上（如 `monkeypatch.setattr(core_run, 'TickClock', ...)`），因此被测入口内部的引用会被拦截；直接替换 `celestialflow.ticker.TickClock` 不会生效。
- 两个入口的 `log_level` / `interval` 均为必填关键字参数；用例通过 `DEFAULT_LOG_LEVEL` / `DEFAULT_TICK_INTERVAL` 显式传入。
- 事件顺序断言依赖“观察者先于 ticker、ticker 先于时钟启动，退出逆序”的实现细节；若调整装配顺序需同步更新用例。
- 相关实现见 `src/celestialflow/assembly/core_run.py`，资源语义另见 `docs/zh-CN/src/assembly/core_run.md`。
