# src/celestialflow/benchmark/__init__.py

> 📅 Last Updated: 2026/11/26

CelestialFlow's benchmarking and cloning utilities module, which provides executor / task graph cloning (clone) and benchmarking (benchmark) capabilities.

This module sits at the top of the dependency chain: it may depend on other modules, but should not be depended on by them.

## Submodules

| File | Description |
|------|-------------|
| `util_benchmark.py` | Executor and task graph performance benchmarking |
| `util_clone.py` | Built-in node and task graph cloning utilities |

## Exported Symbols

`benchmark/__init__.py` contains only the module docstring: it neither defines `__all__` nor includes any import, so the subpackage itself exports no symbols (`from celestialflow.benchmark import ...` will raise `ImportError`). The relevant functions are exposed in two ways:

- `benchmark_executor` and `benchmark_graph` are collectively exported by the top-level package entry `celestialflow/__init__.py` and can be imported directly via `from celestialflow import ...`;
- `clone_node` and `clone_graph` are **internal benchmark tools** and not part of the public API; they should be imported directly from `celestialflow.benchmark.util_clone`.

| Symbol | Definition Location | Recommended Import | Description |
|------|---------|-------------|------|
| `benchmark_executor` | `util_benchmark.py` | `from celestialflow import benchmark_executor` | Multi-mode benchmarking for sync/async `TaskExecutor` |
| `benchmark_graph` | `util_benchmark.py` | `from celestialflow import benchmark_graph` | Multi-mode benchmarking for the entire `TaskGraph` |
| `clone_node` | `util_clone.py` | `from celestialflow.benchmark.util_clone import clone_node` | Clone a built-in task node, preserving the `TaskExecutor` / `TaskSplitter` / `TaskRouter` type (internal tool) |
| `clone_graph` | `util_clone.py` | `from celestialflow.benchmark.util_clone import clone_graph` | Clone a complete `TaskGraph` (with all nodes and connection relationships) (internal tool) |

> Note: `clone_node` / `clone_graph` are not in the top-level package entry's `__all__` and are internal benchmark tools; they are recommended only for use when writing benchmark tests or scenarios that need to quickly reuse node / graph configurations.

## Usage Example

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
print(cloned.get_edges())                        # identical to the original graph
print(type(cloned.node_dict["split"]).__name__)  # TaskSplitter
print(type(cloned.node_dict["route"]).__name__)  # TaskRouter
```

> `clone_graph` covers **all registered nodes** in the graph (in `get_nodes()` order); disconnected components and source-less cyclic graphs can also be copied completely; node types are limited to `TaskExecutor` / `TaskSplitter` / `TaskRouter`, and any other type raises `ConfigurationError`.

## Module Dependency Relationships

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

## Notes

- **Cloning mechanism**: All cloning operations are implemented by constructing new instances and copying key parameters, so the original and cloned objects are completely independent.
- **State isolation**: Each run in benchmarking uses a cloned object to avoid state contamination that could affect test results.
- **Cloning fidelity**: `clone_node` copies `name` / `func` / `execution_mode` / `max_workers` / `max_retries` / `max_queue_size` / `max_info` / `skip_func` and `retry_exceptions`; already-registered observers, runtime queues, graph-level tickers, and statistics are not carried over by cloning.
- **Function references**: Cloning only copies function / callable references, not deep copies of the functions themselves.
- **Event client**: `clone_graph` handles event clients via `clone_event_client()`; `LocalEventClient` gets a new independent instance, while other implementations temporarily share the same instance.
- **Async requirement**: `benchmark_executor` and `benchmark_graph` are both async functions and must be called with `await` or via `asyncio.run`.
- **Internal tool positioning**: `clone_node` / `clone_graph` are not part of the public API and may change signature or semantics with adjustments to benchmark internal implementations.
- **Node type limitations**: Cloning supports `TaskExecutor` / `TaskSplitter` / `TaskRouter` and mixed graphs of them; graphs containing other node types raise `ConfigurationError`.
