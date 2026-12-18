# tests/reporter/test_inject.py

> 📅 最后更新日期: 2026/12/18

## 作用

验证 `celestialflow.reporter.InjectionTicker` 的远端注入拉取行为：处理器自持 HTTP 会话，按 `tick_period = 5` 节拍 GET `/api/pull_injection`，把返回的任务映射与终止符序列依次交给 `InjectionTarget`；同时覆盖未启动、拉取失败、注入失败、会话幂等建立 / 关闭等边界。

## 核心测试对象

| 对象 | 来源 | 说明 |
|------|------|------|
| `InjectionTicker` | `celestialflow.reporter` | 节拍处理器（`Ticker` 子类），`tick_period = 5`；构造参数 `(base_url, session_id, target)` |
| `InjectionTicker.start()` / `stop()` | 同上 | 建立 / 关闭自持的 `requests.Session`，均为幂等 |
| `InjectionTicker.on_tick(event)` | 同上 | 每次触发拉取并注入；未 `start` 抛 `InitializationError`，非 2xx 抛 `ReporterError` |
| `InjectionTarget` | `celestialflow.reporter` | 协议：`inject_tasks(Mapping[str, Iterable[Any]])` + `inject_terminations(Sequence[str])` |
| `TickEvent` | `celestialflow.ticker` | 测试直接构造，不依赖真实时钟 |
| `InitializationError` / `ReporterError` | `celestialflow.runtime.util_errors` | 未初始化 / 拉取失败的预期异常 |

## 关键假对象与辅助函数

| 名称 | 用途 |
|------|------|
| `FakeResponse` | 模拟成功响应：`ok = True`、`status_code = 200`、`json()` 返回预设载荷 |
| `FakeFailResponse` | 模拟失败响应：`ok = False`、`status_code = 500`、`json()` 返回 `{}`（不应被调用） |
| `FakeSession` | `requests.Session` 替身，记录 `(url, params, timeout)` 到 `gets`，`close()` 置 `closed = True` |
| `FakeTarget` | `InjectionTarget` 替身，把每次注入的 `tasks` / `terminations` 追加到列表 |
| `make_event(seq)` | 构造 `seq` 指定、`fired_at` / `wall_time` 固定为 `0.0` 的 `TickEvent` |
| `RaisingTarget`（用例内局部类） | 继承 `FakeTarget`，`inject_tasks` 抛 `RuntimeError("unknown node")` |
| `RecordingSession`（用例内局部类） | 记录被创建的会话实例，用于验证 `start` / `stop` 的幂等性 |

## 测试覆盖矩阵

| 用例 | 覆盖目标 |
|------|---------|
| `test_injection_handler_pulls_and_injects` | 拉取 URL、`session_id` 查询参数、任务与终止符的注入顺序 |
| `test_injection_handler_raises_on_pull_failure` | 非 2xx 抛 `ReporterError`，且不执行任何注入 |
| `test_injection_handler_propagates_inject_failure` | 任务注入异常向上传播且不被包装，终止符注入不再执行 |
| `test_injection_handler_tick_period_is_five` | `tick_period == 5`，命中节拍为 `1, 6, 11` |
| `test_start_creates_session_idempotently` | 连续两次 `start()` 只创建一个会话 |
| `test_stop_closes_session_idempotently` | 连续两次 `stop()` 不报错，会话已关闭 |
| `test_on_tick_without_start_raises` | 未 `start` 时 `on_tick` 抛 `InitializationError` |

## 关键行为细节

### 一次成功拉取

```mermaid
sequenceDiagram
    participant H as InjectionTicker
    participant S as requests.Session
    participant G as InjectionTarget

    H->>S: GET {base_url}/api/pull_injection?session_id=...
    S-->>H: 200 + {"tasks": {...}, "terminations": [...]}
    H->>G: inject_tasks(payload.get("tasks", {}))
    H->>G: inject_terminations(payload.get("terminations", []))
```

- **URL**：`f"{base_url}/api/pull_injection"`。
- **查询参数**：仅 `{"session_id": session_id}`；测试断言 `params["session_id"] == "g1"`。
- **超时**：模块常量 `_PULL_TIMEOUT = 3.0`，`FakeSession.get` 将其记录为第三个元素（测试用 `_timeout` 占位，不断言具体值）。
- **注入顺序**：先 `inject_tasks`，后 `inject_terminations`。任务注入抛异常时终止符不会执行——`test_injection_handler_propagates_inject_failure` 断言 `target.terminations == []`，并用 `pytest.raises(RuntimeError, match="unknown node")` 确认原异常未被包装。
- **缺省键**：载荷缺失时使用 `.get("tasks", {})` 与 `.get("terminations", [])` 的默认空值。

### 拉取失败

- `FakeFailResponse.ok is False` 时，处理器在调用 `json()` 之前抛出 `ReporterError("Failed to pull task injection: 500")`。
- 测试断言 `target.tasks == []` 且 `target.terminations == []`，即失败路径不产生半截注入。

### 节拍缩放

`InjectionTicker.tick_period = 5`，基类 `Ticker.should_tick` 使用 `(event.seq - 1) % tick_period == 0`：

| seq | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|-----|---|---|---|---|---|---|---|---|---|----|----|
| 命中 | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |

以 1 秒基准周期运行时，等效为每 5 秒拉取一次。测试直接遍历 `range(1, 12)` 调用 `should_tick(make_event(seq))`，不启动时钟。

### 会话生命周期

- `start()` 仅在 `session is None` 时创建 `requests.Session`，重复调用不重复创建。
- `stop()` 关闭会话并置回 `None`，重复调用安全。
- `on_tick` 在会话缺失（未 `start` 或已 `stop`）时抛 `InitializationError("injection session is not initialized")`，不会尝试网络请求。
- 测试中的非生命周期用例直接给 `handler.session` 赋 `FakeSession`，从而绕过 `start()` 的会话创建。

## 运行方式

```bash
# 全部执行
uv run pytest tests/reporter/test_inject.py -v

# 仅失败路径
uv run pytest tests/reporter/test_inject.py -k "failure or propagates" -v

# 仅生命周期
uv run pytest tests/reporter/test_inject.py -k "start or stop" -v
```

## 注意事项

- 全部网络交互由 `FakeSession` 替代，不产生真实 HTTP 请求，单文件执行应远低于 1 秒。
- `InjectionTicker` 自持会话所有权，调用方无需再管理 `requests.Session`；测试通过替换模块级 `requests.Session` 观察创建 / 关闭行为。
- `FakeTarget` 记录每次注入的完整对象，因此 `target.tasks == [{"StageA": [1, 2]}]` 同时验证“只注入一次”和“载荷原样传递”。
- 相关实现见 `src/celestialflow/reporter/core_inject.py`，语义说明见 `docs/zh-CN/src/reporter/core_inject.md`。
