# tests/observer/test_hub_lifecycle.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证观察者体系的资源生命周期契约：`Observer` 基类的 `start()` / `stop()` 默认不持有资源、可直接调用；`ObserverHub` 作为组合容器时按注册顺序启动观察者、按逆序停止观察者，并在启动失败时逆序回滚已启动的观察者、在停止失败时汇总异常为 `ExceptionGroup` 且不中断其余观察者的回收。

## 核心测试对象

| 类 / 函数 | 来源 | 说明 |
|-----------|------|------|
| `Observer` | `celestialflow.observer` | 观察者基类，默认 `start()` / `stop()` 为空实现 |
| `ObserverHub` | `celestialflow.observer` | 观察者分发中心，同时是 `Observer` 子类；负责编排其内部观察者的启停 |
| `LifecycleObserver` | 本测试文件内定义 | 记录型观察者：把 `start:<name>` / `stop:<name>` 追加到共享 `log`，并可按 `fail_on_start` / `fail_on_stop` 抛出 `RuntimeError` |

> 本文件内的 `LifecycleObserver` 只是测试用记录器，与 `celestialflow.persist.LifecycleObserver`（生命周期持久化观察者）同名但无关。

## 测试覆盖矩阵

| 用例 | 覆盖目标 |
|------|---------|
| `test_base_observer_start_stop_are_noop` | `Observer().start()` 与 `Observer().stop()` 可直接调用，不持有资源、不报错 |
| `test_hub_starts_in_order_and_stops_in_reverse` | 注册 `a`、`b` 后，`hub.start()` 产生 `["start:a", "start:b"]`；`hub.stop()` 产生 `["stop:b", "stop:a"]` |
| `test_hub_rolls_back_started_observers_on_start_failure` | 注册 `a`（正常）、`b`（`start` 抛 `RuntimeError("b start")`）、`c`（正常）；`hub.start()` 抛出 `b start`，日志为 `["start:a", "stop:a"]`，即只逆序回滚已启动者，`c` 从未启动 |
| `test_hub_stop_aggregates_failures_and_keeps_stopping` | 注册 `a`（正常）、`b`（`stop` 抛异常）；`hub.stop()` 抛 `ExceptionGroup`，同时 `a` 仍被停止（日志为 `["stop:a"]`） |

## 关键流程

```mermaid
sequenceDiagram
    participant C as 调用方
    participant H as ObserverHub
    participant A as observer a
    participant B as observer b
    C->>H: start()
    H->>A: start()
    A-->>H: 成功，记入 started
    H->>B: start()
    B-->>H: 抛异常
    H->>A: stop()（逆序回滚，异常被 suppress）
    H-->>C: 重新抛出原始异常
```

```mermaid
stateDiagram-v2
    [*] --> Starting: start()
    Starting --> Started: 全部 start() 成功
    Starting --> RolledBack: 某个 start() 失败
    RolledBack --> [*]: 逆序 stop 已启动者后抛出原异常
    Started --> Stopping: stop()
    Stopping --> [*]: 逆序 stop；失败汇总为 ExceptionGroup
```

## 边界条件与语义

- **启动顺序**：严格按注册顺序遍历观察者快照；任一观察者 `start()` 抛异常后，后续观察者不再启动。
- **启动失败回滚**：仅对已成功启动的观察者按逆序调用 `stop()`，回滚过程中的异常被 `suppress` 吞掉，最终重新抛出最初的启动异常，避免掩盖根因。
- **停止顺序**：按注册顺序的逆序调用 `stop()`，与启动顺序对称。
- **停止失败聚合**：单个观察者 `stop()` 抛出的异常只收集不中断，全部处理完后以 `ExceptionGroup("failed to stop observers", exceptions)` 统一抛出。
- **无显式关闭状态**：`ObserverHub` 不维护 `closed` 标记，`stop()` 可重复调用，每次都会再次逆序调用各观察者的 `stop()`；因此「重复启停安全」依赖 `Observer.stop()` 实现自身幂等（基类契约如此要求），本文件未直接断言 hub 层的重复启停。
- **关闭后行为**：`stop()` 不会清空已注册观察者，也不会禁用事件分发；`on_event()` 与 `find()` 不受启停状态影响。

## 运行方式

```bash
# 全部执行
pytest tests/observer/test_hub_lifecycle.py -v

# 仅运行启动编排相关用例
pytest tests/observer/test_hub_lifecycle.py -k "start" -v

# 仅运行停止编排相关用例
pytest tests/observer/test_hub_lifecycle.py -k "stop" -v
```

## 注意事项

- 用例直接构造 `ObserverHub`，不依赖 `TaskExecutor` / `TaskGraph`，因此只覆盖 hub 自身的编排逻辑，不涉及运行入口（`run_local_resources` / `run_reporting_resources`）中 `observers.start()` / `observers.stop()` 的调用时机。
- 共享 `log` 列表在两次断言之间会 `clear()`，用于分别验证启动序列与停止序列。
- 相关实现位于 `src/celestialflow/observer/core_hub.py`（`start` / `stop`）与 `src/celestialflow/observer/core_observer.py`（基类默认实现）。
