# src/celestialflow/node/__init__.py

> 📅 最后更新日期: 2026/12/18

## 作用

`celestialflow.node` 包对外暴露节点层的全部公共 API。它从 `core_nodes` 模块重新导出 `TaskExecutor`、`TaskSplitter` 与 `TaskRouter`，为任务图提供"执行、拆分、路由"三类可直接作为图节点使用的流水线组件。

## 公开导出符号（`__all__`）

```python
from celestialflow.node import (
    TaskExecutor,  # 通用任务执行器
    TaskSplitter,  # 1→N 任务拆分器
    TaskRouter,  # 条件路由器
)
```

完整 `__all__`：

```python
__all__ = [
    "TaskExecutor",
    "TaskRouter",
    "TaskSplitter",
]
```

> ⚠️ `BaseTaskNode` 与 `TaskDispatch` **不**在 `__all__` 中，属于内部抽象，由 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 在构造时内部使用，外部代码不应直接依赖。

## 三个核心节点类

| 导出符号 | 源模块 | 父类 | 用途 |
|---------|-------|------|------|
| `TaskExecutor` | `core_nodes` | `BaseTaskNode[T, R, R]` | 通用任务执行器，把单个输入映射为单个结果 |
| `TaskSplitter` | `core_nodes` | `BaseTaskNode[T, Iterable[RItem], RItem]` | 拆分器，将单个任务拆为多个子任务（1→N） |
| `TaskRouter` | `core_nodes` | `BaseTaskNode[T, dict[str, Y], Y]` | 路由器，`func` 返回 `{下游名称: 载荷}` 映射并据此分发 |

> 三个节点类均未定义自己的 `__init__`，直接复用 `BaseTaskNode.__init__(name, func, *, execution_mode="serial", max_workers=None, max_retries=1, max_queue_size=0, max_info=50, skip_func=None, delay_func=None)`；`func` 必填。

## 使用示例

### TaskExecutor — 独立执行一组任务

```python
from celestialflow.node import TaskExecutor


def double(x: int) -> int:
    return x * 2


executor = TaskExecutor("Doubler", func=double, execution_mode="serial")
executor.run([1, 2, 3, 4, 5])

for task, result in executor.get_success_pairs():
    print(f"{task} -> {result}")
```

### TaskSplitter — 把一个集合拆成多条子任务

```python
from celestialflow.node import TaskSplitter


def split_chars(text: str) -> list[str]:
    return list(text)


splitter = TaskSplitter("CharSplitter", split_chars)

# 配合下游 TaskGraph:
# graph.connect([splitter], [downstream])
# splitter.run(["abc"])
```

### TaskRouter — 按条件路由到不同下游

```python
from celestialflow.node import TaskRouter


def route_by_length(text: str) -> dict[str, str]:
    target = "LongPath" if len(text) > 5 else "ShortPath"
    return {target: text}


router = TaskRouter("LengthRouter", route_by_length)
# graph.connect([router], [long_node, short_node])
```

## 与其它模块的关联

- **`core_node`**: 定义基类 `BaseTaskNode`，是所有节点的运行时骨架；内部调度器 `TaskDispatch` 位于 `core_dispatch`。
- **`core_nodes`**: 提供三个公共节点类。
- **`core_dispatch`**: 定义 `TaskDispatch`，按 `execution_mode` 串行 / 线程 / 异步消费节点的任务队列。
- **`runtime`**: 节点依赖 `TaskEnvelope` / `TaskInQueue` / `TaskOutQueue` / `EventClient` / `TerminationSignal` / `CTreeEvent` 进行队列与事件通信。
- **`observer`**: 节点通过 `ObserverHub` 广播事件（统一入口 `observers.on_event(event)`），`MetricsObserver` 依据事件维护计数。
- **`persist`**: `LifecycleObserver` / `LogObserver` 作为观察者消费事件，将任务生命周期与日志落盘（内部各自持有 `LifecycleInlet` / `LifecycleSpout`、`LogInlet` / `LogSpout`）。
- **`assembly`**: 单节点独立运行时由 `run_local_resources` 装配 `MetricsObserver` / `LifecycleObserver` / `LogObserver`，并连同时钟驱动节点的 `tickers` hub。
- **`ticker`**: 节点持有 `TickHub`（`add_ticker` / `get_tickers`）；独立运行时由装配层用 `TickClock` 驱动，参与图调度时被图级 hub 收纳。

## 注意事项

1. **基类非公共 API**：`BaseTaskNode` 与 `TaskDispatch` 不会出现在 `__all__` 中。如需自定义节点行为，请继承 `TaskExecutor` 并覆写 `on_task_success`。
2. **入口层一致性**：从 `celestialflow` 顶层包入口（`docs/zh-CN/src/__init__.md`）也可直接 `import` 上述三个符号。
3. **生命周期**：所有节点 `start()` / `start_async()` 是一次性调用，执行完毕后应新建实例而不是复位复用。