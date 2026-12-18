# src/celestialflow/benchmark/__init__.py

> 📅 最后更新日期: 2026/12/18

CelestialFlow 的基准测试与克隆工具模块，提供执行器 / 任务图的克隆（clone）与基准测试（benchmark）能力。

该模块位于依赖链顶层：可以依赖其他模块，但不应被其他模块依赖。

## 子模块

| 文件 | 说明 |
|------|------|
| `util_benchmark.py` | 执行器与任务图性能基准测试 |
| `util_clone.py` | 内置节点与任务图克隆工具 |

## 导出符号

`benchmark/__init__.py` 只包含模块 docstring：既未定义 `__all__`，也没有任何 import，因此子包本身不导出符号（`from celestialflow.benchmark import ...` 会抛出 `ImportError`）。相关函数通过以下两种方式暴露：

- `benchmark_executor`、`benchmark_graph` 由顶层包入口 `celestialflow/__init__.py` 集中导出，可直接 `from celestialflow import ...`；
- `clone_node`、`clone_graph` 属于 **benchmark 内部工具**，不属于公共 API，应直接从 `celestialflow.benchmark.util_clone` 导入。

| 符号 | 定义位置 | 推荐导入方式 | 说明 |
|------|---------|-------------|------|
| `benchmark_executor` | `util_benchmark.py` | `from celestialflow import benchmark_executor` | 对同步 / 异步 `TaskExecutor` 进行多模式基准测试 |
| `benchmark_graph` | `util_benchmark.py` | `from celestialflow import benchmark_graph` | 对整个 `TaskGraph` 进行多模式基准测试 |
| `clone_node` | `util_clone.py` | `from celestialflow.benchmark.util_clone import clone_node` | 克隆内置任务节点，保留 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 类型（内部工具） |
| `clone_graph` | `util_clone.py` | `from celestialflow.benchmark.util_clone import clone_graph` | 克隆完整 `TaskGraph`（含全部节点与连接关系）（内部工具） |

> 注：`clone_node` / `clone_graph` 不在顶层包入口的 `__all__` 中，且属于 benchmark 内部工具，建议仅在编写基准测试或需要快速复用节点 / 图配置的场景下使用。

## 使用示例

```python
from celestialflow import TaskExecutor, TaskGraph, TaskRouter, TaskSplitter
from celestialflow.benchmark.util_clone import clone_graph


def split(task: int) -> list[int]:
    return [task, task + 1]


def route(task: int) -> dict[str, int]:
    return {"even": task} if task % 2 == 0 else {"odd": task}


def work(task: int) -> int:
    return task * 2


splitter = TaskSplitter("split", split)
router = TaskRouter("route", route)
even = TaskExecutor("even", work)
odd = TaskExecutor("odd", work)

graph = TaskGraph(name="Demo", graph_mode="thread")
graph.set_nodes([splitter, router, even, odd])
graph.connect([splitter], [router])
graph.connect([router], [even, odd])

cloned = clone_graph(graph)

print(cloned.get_nodes())                        # ['split', 'route', 'even', 'odd']
print(cloned.get_edges())                        # 与原图一致
print(type(cloned.node_dict["split"]).__name__)  # TaskSplitter
print(type(cloned.node_dict["route"]).__name__)  # TaskRouter
```

> `clone_graph` 覆盖图中**全部已注册节点**（按 `get_nodes()` 顺序），非连通分量与无源环图也能完整复制；节点类型限 `TaskExecutor` / `TaskSplitter` / `TaskRouter`，其他类型会抛 `ConfigurationError`。

## 模块依赖关系

```mermaid
graph TD
    subgraph benchmark
        UB["util_benchmark"]
        UC["util_clone"]
    end

    subgraph node
        N["TaskExecutor / TaskSplitter / TaskRouter"]
    end

    subgraph graph
        G["TaskGraph"]
    end

    subgraph runtime
        R["format_table / clone_event_client / ConfigurationError"]
    end

    UB --> UC
    UB --> N
    UB --> G
    UB --> R
    UC --> N
    UC --> G
    UC --> R
```

## 注意事项

- **克隆机制**：所有克隆操作通过构造新实例并复制关键参数实现，原对象与克隆对象在节点状态层面相互独立。
- **状态隔离**：基准测试中每次运行都使用克隆对象，避免状态污染影响测试结果。
- **克隆保真度**：`clone_node` 复制 `name` / `func` / `execution_mode` / `max_workers` / `max_retries` / `max_queue_size` / `max_info` / `skip_func` / `delay_func` 与 `retry_exceptions`；已注册的观察者、运行期队列、节点级与图级 ticker 与统计结果不会随克隆传递。
- **函数引用**：克隆只复制函数 / 可调用对象引用，不深拷贝函数本身。
- **事件客户端**：`clone_graph` 通过 `clone_event_client()` 处理事件客户端；`LocalEventClient` 会得到新的独立实例，其他实现暂时共享同一实例。
- **异步要求**：`benchmark_executor` 和 `benchmark_graph` 均为异步函数，需要 `await` 或 `asyncio.run()` 调用。
- **内部工具定位**：`clone_node` / `clone_graph` 不是公共 API，可能随 benchmark 内部实现调整而改变签名或语义。
- **节点类型限制**：克隆支持 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 及其混合图；含其他节点类型时抛 `ConfigurationError`。
