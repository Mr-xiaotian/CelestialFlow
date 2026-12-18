# src/celestialflow/benchmark/util_clone.py

> 📅 最后更新日期: 2026/12/18

`benchmark/util_clone.py` 提供**节点与任务图克隆**工具，用于基准测试和配置复用。它只支持框架内置的任务节点 `TaskExecutor` / `TaskSplitter` / `TaskRouter`，并在克隆时保留内置节点的具体类型（不会全部退化为 `TaskExecutor`）。

> ⚠️ 本文件属于 benchmark 内部工具，**不是公共 API**；`clone_node` / `clone_graph` 不会从 `celestialflow` 顶层包入口导出。需要时直接从 `celestialflow.benchmark.util_clone` 导入。

## 设计目的

性能测试需要对同一份图配置反复运行，而 `TaskGraph` / 节点实例是一次性对象，运行会修改内部状态。克隆工具通过构造全新实例创建独立副本，避免状态污染。

## 核心函数

### clone_node

```python
type CloneableTaskNode = (
    TaskExecutor[Any, Any] | TaskSplitter[Any, Any] | TaskRouter[Any, Any]
)

@overload
def clone_node[T, R](node: TaskExecutor[T, R]) -> TaskExecutor[T, R]: ...

@overload
def clone_node[T, RItem](node: TaskSplitter[T, RItem]) -> TaskSplitter[T, RItem]: ...

@overload
def clone_node[T, Y](node: TaskRouter[T, Y]) -> TaskRouter[T, Y]: ...

def clone_node(node: CloneableTaskNode) -> CloneableTaskNode: ...
```

克隆流程：

1. `_get_clone_init_kwargs(node)` 收集构造参数；
2. 依据 `isinstance` 选择具体类型（`TaskExecutor` / `TaskSplitter`，其余按 `TaskRouter`）构造新实例；
3. 通过 `set_retry_exceptions(*node.retry_exceptions)` 复制重试异常配置；
4. 返回独立的新节点，不复用原节点的观察者、队列与事件客户端。

复制的配置：

| 配置 | 说明 |
|------|------|
| `name` | 节点名称 |
| `func` | 任务函数（仅复制引用，不深拷贝） |
| `execution_mode` | 执行模式 |
| `max_workers` | 并发限制 |
| `max_retries` | 最大重试次数 |
| `max_queue_size` | 队列容量上限 |
| `max_info` | 日志信息最大长度 |
| `skip_func` | 任务跳过判定函数（复制引用） |
| `delay_func` | 重试延迟函数（复制引用） |
| `retry_exceptions` | 可重试异常类型（构造后通过 `set_retry_exceptions()` 复制） |

**不复制的内容**：

- 已注册的观察者（`add_observer()` / `observers`）；
- 原节点的事件客户端（新节点初始化自身的 `LocalEventClient`；加入克隆图时由 `TaskGraph.set_nodes()` / `set_ctree()` 注入克隆图共享的客户端）；
- 运行期队列、ticker、计数器与统计结果。

> 类型签名只接受三类内置节点；运行时按 `isinstance` 分支构造，没有额外的显式类型校验。不要传入自定义节点子类。

### clone_graph

```python
def clone_graph(graph: TaskGraph) -> TaskGraph: ...
```

克隆流程：

1. 通过 `graph.get_nodes()` 取得**已注册的全部节点**（按注册顺序，包含非连通分量与无源环图）；
2. 逐个从 `graph.node_dict` 取出节点并检查类型：必须是 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 之一，否则抛 `ConfigurationError`；
3. 对每个节点调用 `clone_node()`，建立「原节点名 → 克隆节点」映射；
4. 以 `graph.name`、`graph.graph_mode` 创建新 `TaskGraph`，用 `set_nodes()` 注册全部克隆节点；
5. 遍历 `graph.order_graph.out_edges` 重建连接（空出边跳过），保持原图的边关系；
6. 用 `clone_event_client(graph.ctree_client)` 设置克隆图的事件客户端。

> `clone_graph` 覆盖**全部已注册节点**：非连通节点、没有源节点的环图都能完整复制。克隆图的节点顺序与 `graph.get_nodes()` 一致。

> `clone_event_client()` 对 `LocalEventClient` 返回新的本地实例；对其他事件客户端实现暂时直接复用同一实例（共享）。

## 使用示例

### 克隆单个节点

```python
from celestialflow import TaskExecutor, TaskSplitter
from celestialflow.benchmark.util_clone import clone_node


def process(x: int) -> int:
    return x * 2


executor = TaskExecutor(
    "Processor",
    process,
    execution_mode="thread",
    max_workers=10,
    max_retries=3,
)
cloned = clone_node(executor)
print(type(cloned).__name__, cloned.execution_mode)  # TaskExecutor thread
executor.run(range(10))   # 原对象与克隆对象状态独立
cloned.run(range(10))

splitter = TaskSplitter("Splitter", lambda x: [x, x + 1])
cloned_splitter = clone_node(splitter)
print(type(cloned_splitter).__name__)  # TaskSplitter
```

### 克隆任务图（含内置节点混合类型）

```python
from celestialflow import TaskExecutor, TaskGraph, TaskRouter, TaskSplitter
from celestialflow.benchmark.util_clone import clone_graph

splitter = TaskSplitter("split", lambda task: [task, task + 1])
router = TaskRouter(
    "route",
    lambda task: {"even": task} if task % 2 == 0 else {"odd": task},
)
even = TaskExecutor("even", lambda task: task)
odd = TaskExecutor("odd", lambda task: task)

graph = TaskGraph(name="CloneDemo", graph_mode="thread")
graph.set_nodes([splitter, router, even, odd])
graph.connect([splitter], [router])
graph.connect([router], [even, odd])

cloned = clone_graph(graph)

print(cloned.get_nodes())  # ['split', 'route', 'even', 'odd']
print(cloned.get_edges())
# {'split': ['route'], 'route': ['even', 'odd'], 'even': [], 'odd': []}
print(type(cloned.node_dict["split"]).__name__)   # TaskSplitter
print(type(cloned.node_dict["route"]).__name__)   # TaskRouter
```

### 非连通与无源环图

```python
from celestialflow import TaskExecutor, TaskGraph
from celestialflow.benchmark.util_clone import clone_graph

a = TaskExecutor("A", lambda x: x)
b = TaskExecutor("B", lambda x: x)
c = TaskExecutor("C", lambda x: x)

graph = TaskGraph("Disconnected")
graph.set_nodes([a, b, c])
graph.connect([a], [b])  # C 是非连通节点

cloned = clone_graph(graph)
print(cloned.get_nodes())  # ['A', 'B', 'C']
print(cloned.get_edges())  # {'A': ['B'], 'B': [], 'C': []}
```

## 注意事项

1. **节点类型限制**：只支持 `TaskExecutor` / `TaskSplitter` / `TaskRouter`；`clone_graph` 遇到其他节点类型会抛 `ConfigurationError`，且不会生成部分克隆结果。
2. **保留内置节点类型**：`TaskSplitter` / `TaskRouter` 克隆后仍是各自类型，不会退化为 `TaskExecutor`；自定义节点子类不在支持范围内，克隆结果为对应的内置基类实例。
3. **覆盖全部节点**：克隆基于 `graph.get_nodes()`，非连通分量与无源环图也能完整复制。
4. **状态独立**：克隆体是全新实例；修改克隆节点的配置不会影响原节点。
5. **配置损失面很小**：`clone_node` 会复制 `max_queue_size`、`skip_func` 与 `delay_func`；不复制观察者、运行期队列与运行统计。`clone_graph` 也不会携带原图的图级观察者与已注册 ticker，需要时在克隆后重新注册。
6. **函数引用**：只复制函数 / 可调用对象引用，不深拷贝。
7. **内部工具**：签名与语义可能随 benchmark 内部实现调整，不建议在业务代码中依赖。
