# src/celestialflow/benchmark/util_clone.py

> 📅 Last Updated: 2026/11/26

`benchmark/util_clone.py` provides **node and task graph cloning** utilities for benchmarking and configuration reuse. It only supports the framework's built-in task nodes `TaskExecutor` / `TaskSplitter` / `TaskRouter`, and preserves node subclass types when cloning.

> ⚠️ This file is an internal benchmark tool, **not public API**; `clone_node` / `clone_graph` are not exported from the top-level `celestialflow` package entry. Import them directly from `celestialflow.benchmark.util_clone` when needed.

## Design Purpose

Performance tests need to run the same graph configuration repeatedly, but `TaskGraph` / node instances are one-shot objects whose internal state is modified by a run. The cloning utilities create independent copies by constructing brand-new instances, avoiding state contamination.

## Main Functions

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

Cloning flow:

1. `_get_clone_init_kwargs(node)` collects the constructor arguments;
2. The concrete type is chosen by `isinstance` (`TaskExecutor` / `TaskSplitter`, everything else as `TaskRouter`) and a new instance is constructed;
3. The retry exception configuration is copied via `set_retry_exceptions(*node.retry_exceptions)`;
4. Returns the independent new node, without reusing the original node's observers, queues, or event client.

Copied configuration:

| Configuration | Description |
|------|------|
| `name` | Node name |
| `func` | Task function (only the reference is copied, no deep copy) |
| `execution_mode` | Execution mode |
| `max_workers` | Concurrency limit |
| `max_retries` | Max retry count |
| `max_queue_size` | Upper bound on queue capacity |
| `max_info` | Max log info length |
| `skip_func` | Task skip predicate function (reference copied) |
| `retry_exceptions` | Retryable exception types (copied after construction via `set_retry_exceptions()`) |

**Content that is not copied**:

- Already-registered observers (`add_observer()` / `observers`);
- Event client (re-injected by `TaskGraph.set_nodes()` / `set_ctree()`);
- Runtime queues, counters, and statistics.

> The type signature only accepts the three built-in node classes; at runtime the branch is chosen by `isinstance`, with no extra explicit type validation. Do not pass custom node subclasses.

### clone_graph

```python
def clone_graph(graph: TaskGraph) -> TaskGraph: ...
```

Cloning flow:

1. Obtain **all registered nodes** via `graph.get_nodes()` (in registration order, including disconnected components and source-less cyclic graphs);
2. Take each node from `graph.node_dict` and check its type: it must be one of `TaskExecutor` / `TaskSplitter` / `TaskRouter`, otherwise `ConfigurationError` is raised;
3. Call `clone_node()` on each node, building a "original node name → cloned node" mapping;
4. Create a new `TaskGraph` with `graph.name` and `graph.graph_mode`, and register all cloned nodes with `set_nodes()`;
5. Traverse `graph.order_graph.out_edges` to rebuild the connections (empty out-edges are skipped), preserving the original graph's edge relationships;
6. Set the cloned graph's event client with `clone_event_client(graph.ctree_client)`.

> `clone_graph` covers **all registered nodes**: disconnected nodes and cyclic graphs without a source node are copied completely. The cloned graph's node order matches `graph.get_nodes()`.

> `clone_event_client()` returns a new local instance for `LocalEventClient`; for other event client implementations it currently reuses the same instance directly (shared).

## Usage Examples

### Cloning a Single Node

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
executor.run(range(10))   # the original and the clone have independent state
cloned.run(range(10))

splitter = TaskSplitter("Splitter", lambda x: [x, x + 1])
cloned_splitter = clone_node(splitter)
print(type(cloned_splitter).__name__)  # TaskSplitter
```

### Cloning a Task Graph (with mixed built-in node types)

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

### Disconnected and Source-less Cyclic Graphs

```python
from celestialflow import TaskExecutor, TaskGraph
from celestialflow.benchmark.util_clone import clone_graph

a = TaskExecutor("A", lambda x: x)
b = TaskExecutor("B", lambda x: x)
c = TaskExecutor("C", lambda x: x)

graph = TaskGraph("Disconnected")
graph.set_nodes([a, b, c])
graph.connect([a], [b])  # C is a disconnected node

cloned = clone_graph(graph)
print(cloned.get_nodes())  # ['A', 'B', 'C']
print(cloned.get_edges())  # {'A': ['B'], 'B': [], 'C': []}
```

## Notes

1. **Node type limitation**: Only `TaskExecutor` / `TaskSplitter` / `TaskRouter` are supported; `clone_graph` raises `ConfigurationError` on encountering other node types, and does not produce a partial clone result.
2. **Subclass types preserved**: `TaskSplitter` / `TaskRouter` remain their own types after cloning and do not degrade into `TaskExecutor`.
3. **All nodes covered**: Cloning is based on `graph.get_nodes()`, so disconnected components and source-less cyclic graphs are copied completely.
4. **State independence**: A clone is a brand-new instance; modifying a cloned node's configuration does not affect the original node.
5. **Very little configuration loss**: `clone_node` copies `max_queue_size` and `skip_func`; it does not copy observers, runtime queues, or run statistics. `clone_graph` also does not carry over the original graph's graph-level observers or registered tickers — re-register them after cloning if needed.
6. **Function references**: Only function / callable references are copied, not deep copies.
7. **Internal tool**: The signature and semantics may change with the internal benchmark implementation; avoid depending on them in business code.
