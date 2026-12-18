# src/celestialflow/reporter/core_inject.py

> 📅 最后更新日期: 2026/12/18

`core_inject.py` 实现**远程任务注入**：`InjectionTicker` 作为节拍 ticker，按固定拍数从远程服务拉取待注入的任务与终止符，交给 `InjectionTarget`（通常是 `TaskGraph`）。

处理器自持 HTTP 会话：在 `start()` 中建立、在 `stop()` 中关闭，调用方无需管理。

## 核心对象

| 对象 | 类型 | 职责 |
|------|------|------|
| `InjectionTarget` | `Protocol` | 注入目标的最小接口：只要求两个注入方法 |
| `InjectionTicker` | `Ticker` 子类 | 每 `tick_period=5` 拍 GET 一次注入接口并调用目标 |
| `_PULL_TIMEOUT` | 模块常量 | 单次拉取超时，`3.0` 秒 |

## InjectionTarget

```python
class InjectionTarget(Protocol):
    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None: ...

    def inject_terminations(self, nodes: Sequence[str]) -> None: ...
```

| 方法 | 参数 | 说明 |
|------|------|------|
| `inject_tasks` | `Mapping[str, Iterable[Any]]` | 节点名到任务可迭代对象的映射；每个值只应被遍历一次 |
| `inject_terminations` | `Sequence[str]` | 需要注入终止符的节点名序列 |

> 该协议刻意只暴露注入语义，不暴露节点容器与持久化细节，使上报模块与图结构解耦。`TaskGraph` 恰好实现了这两个方法，因此可以直接作为 `target`。

## InjectionTicker

```python
class InjectionTicker(Ticker):
    tick_period: int = 5

    def __init__(
        self,
        base_url: str,
        session_id: str,
        target: InjectionTarget,
    ) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
```

| 参数 | 说明 |
|------|------|
| `base_url` | 远程服务基础地址，例如 `http://127.0.0.1:5005` |
| `session_id` | 上报会话标识，作为查询参数 `session_id` 提交 |
| `target` | 注入目标，通常是任务图 |

### 生命周期

| 方法 | 行为 |
|------|------|
| `start()` | 建立 `requests.Session`；已存在时不重复创建（幂等） |
| `stop()` | 关闭会话并置空；未创建时直接返回（幂等） |
| `on_tick(event)` | 使用当前会话拉取并注入；会话不存在时抛 `InitializationError` |

> `TickHub.start()` 会在时钟启动前调用 `start()`，因此第一拍到达时会话已就绪；`TickHub.stop()` 按逆序调用 `stop()` 关闭会话。

### 节拍缩放

`tick_period = 5` 表示「每 5 拍执行一次」。实际周期由 `TickClock` 的基准周期决定：

| `TickClock.interval` | 实际拉取周期 |
|:--------------------:|:------------:|
| `1.0` 秒（默认） | 5 秒 |
| `0.5` 秒 | 2.5 秒 |
| `2.0` 秒 | 10 秒 |

过滤器使用 `Ticker.should_tick()`：`(seq - 1) % tick_period == 0`，因此第 1、6、11… 拍命中（相位锚定在 `seq == 1`）。

### 单拍流程

```mermaid
sequenceDiagram
    autonumber
    participant C as TickClock / TickHub
    participant T as InjectionTicker
    participant S as requests.Session
    participant R as 远程服务
    participant G as InjectionTarget

    C->>T: on_tick(event)
    alt 会话未初始化
        T-->>C: raise InitializationError
    else 已 start
        T->>S: get(base_url + "/api/pull_injection", params={session_id}, timeout=3.0)
        S->>R: GET /api/pull_injection?session_id=...
        R-->>S: JSON {tasks, terminations}
        S-->>T: Response
        alt not res.ok
            T-->>C: raise ReporterError
        else res.ok
            T->>T: payload = res.json()
            T->>G: inject_tasks(payload.get("tasks", {}))
            T->>G: inject_terminations(payload.get("terminations", []))
        end
    end
```

### 期望的响应结构

```json
{
  "tasks": {
    "A": [1, 2, 3],
    "B": ["x"]
  },
  "terminations": ["A"]
}
```

- `tasks`：缺省为 `{}`；
- `terminations`：缺省为 `[]`；
- 两个键都由服务端决定，处理器只负责取出并原样交给目标。

### 异常语义

| 情况 | 行为 |
|------|------|
| 处理器尚未 `start()` | 抛 `InitializationError("injection session is not initialized")` |
| HTTP 响应非 2xx | 抛 `ReporterError("Failed to pull task injection: <status>")` |
| 连接失败 / 超时 | `requests` 自身异常原样抛出 |
| `inject_tasks()` 抛异常 | 异常原样抛出，且**不会**继续执行 `inject_terminations()` |
| 处理器异常 | 由所属 `TickHub` 捕获并交给 `handle_exception()`（默认打印回溯），后续节拍继续 |

> 处理器本身没有重试与去重逻辑：拉取失败只影响当前拍；下一拍会重新请求。服务端应保证同一 `session_id` 下的注入接口幂等，或自行处理重复投递。

## 使用示例

下面的示例用最小替身替代 HTTP 会话与图，演示一次拉取与注入。示例把测试替身赋给公开的 `ticker.session` 属性，仅用于离线演示；生产环境由 `start()` 创建真实会话：

```python
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from celestialflow.reporter import InjectionTicker
from celestialflow.ticker import TickEvent


class StubResponse:
    ok = True
    status_code = 200

    def json(self) -> dict[str, Any]:
        return {
            "tasks": {"A": [1, 2]},
            "terminations": ["A"],
        }


class StubSession:
    def get(self, url, params=None, timeout=None):
        print("GET", url, params, timeout)
        return StubResponse()


class DemoGraph:
    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None:
        print("tasks:", {node: list(values) for node, values in tasks.items()})

    def inject_terminations(self, nodes: Sequence[str]) -> None:
        print("terminations:", list(nodes))


ticker = InjectionTicker(
    base_url="http://127.0.0.1:5005",
    session_id="session-1",
    target=DemoGraph(),
)
ticker.session = StubSession()  # 离线演示；生产环境使用 ticker.start()

# seq=6 命中 tick_period=5（第 1、6、11… 拍）
event = TickEvent(seq=6, fired_at=5.0, wall_time=0.0)
if ticker.should_tick(event):
    ticker.on_tick(event)
```

输出：

```text
GET http://127.0.0.1:5005/api/pull_injection {'session_id': 'session-1'} 3.0
tasks: {'A': [1, 2]}
terminations: ['A']
```

## 注意事项

1. **会话自管理**：`InjectionTicker` 在 `start()` 中创建会话、在 `stop()` 中关闭；调用方不要再传入或关闭会话。
2. **`event` 参数未使用**：`on_tick(event)` 的触发节奏完全由 `tick_period` 控制，处理器不读取 `TickEvent` 的字段。
3. **`target` 的 `inject_tasks` 入参类型是 `Mapping[str, Iterable[Any]]`**：值可以是 range、生成器、列表等任意可迭代对象，但只会被消费一次。
4. **注入失败不会自动回滚**：若 `inject_tasks()` 已部分注入后抛异常，已注入的任务仍留在图中；这是目标对象自身的语义，处理器不介入。
5. **只在图级启用**：`run_local_resources()`（独立节点、未启用上报的图）不装配注入 ticker；只有 `run_reporting_resources()` 会创建它。
