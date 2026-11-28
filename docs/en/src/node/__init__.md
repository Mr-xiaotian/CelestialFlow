# src/celestialflow/node/__init__.py

> 📅 Last Updated: 2026/11/26

## Purpose

The `celestialflow.node` package exposes the full public API of the node layer. It re-exports `TaskExecutor`, `TaskSplitter`, and `TaskRouter` from the `core_nodes` module, providing three types of pipeline components—execution, splitting, and routing—that can be directly used as graph nodes in the task graph.

## Public Exported Symbols (`__all__`)

```python
from celestialflow.node import (
    TaskExecutor,  # General task executor
    TaskSplitter,  # 1→N task splitter
    TaskRouter,  # Conditional router
)
```

Complete `__all__`:

```python
__all__ = [
    "TaskExecutor",
    "TaskRouter",
    "TaskSplitter",
]
```

> ⚠️ `BaseTaskNode` and `TaskDispatch` are **not** in `__all__`; they are internal abstractions used internally by `TaskExecutor` / `TaskSplitter` / `TaskRouter` during construction. External code should not depend on them directly.

## Three Core Node Classes

| Exported Symbol | Source Module | Parent Class | Purpose |
|---------|-------|------|------|
| `TaskExecutor` | `core_nodes` | `BaseTaskNode[T, R, R]` | General task executor, mapping a single input to a single result |
| `TaskSplitter` | `core_nodes` | `BaseTaskNode[T, Iterable[RItem], RItem]` | Splitter, splitting a single task into multiple sub-tasks (1→N) |
| `TaskRouter` | `core_nodes` | `BaseTaskNode[T, dict[str, Y], Y]` | Router; `func` returns a `{downstream name: payload}` mapping and dispatches accordingly |

> None of the three node classes defines its own `__init__`; they directly reuse `BaseTaskNode.__init__(name, func, *, execution_mode="serial", max_workers=None, max_retries=1, max_queue_size=0, max_info=50, skip_func=None)`; `func` is required.

## Usage Examples

### TaskExecutor — Execute a group of tasks independently

```python
from celestialflow.node import TaskExecutor


def double(x: int) -> int:
    return x * 2


executor = TaskExecutor("Doubler", func=double, execution_mode="serial")
executor.run([1, 2, 3, 4, 5])

for task, result in executor.get_success_pairs():
    print(f"{task} -> {result}")
```

### TaskSplitter — Split a collection into multiple sub-tasks

```python
from celestialflow.node import TaskSplitter


def split_chars(text: str) -> list[str]:
    return list(text)


splitter = TaskSplitter("CharSplitter", split_chars)

# Pair with downstream TaskGraph:
# graph.connect([splitter], [downstream])
# splitter.run(["abc"])
```

### TaskRouter — Route to different downstream based on conditions

```python
from celestialflow.node import TaskRouter


def route_by_length(text: str) -> dict[str, str]:
    target = "LongPath" if len(text) > 5 else "ShortPath"
    return {target: text}


router = TaskRouter("LengthRouter", route_by_length)
# graph.connect([router], [long_node, short_node])
```

## Relationship with Other Modules

- **`core_node`**: Defines the base class `BaseTaskNode`, the runtime skeleton for all nodes; the internal scheduler `TaskDispatch` lives in `core_dispatch`.
- **`core_nodes`**: Provides the three public node classes.
- **`core_dispatch`**: Defines `TaskDispatch`, which consumes a node's task queue serially / via threads / asynchronously according to `execution_mode`.
- **`runtime`**: Nodes depend on `TaskEnvelope` / `TaskInQueue` / `TaskOutQueue` / `EventClient` / `TerminationSignal` / `CTreeEvent` for queue and event communication.
- **`observer`**: Nodes broadcast events through `ObserverHub` (the unified entry point is `observers.on_event(event)`); `MetricsObserver` maintains counts based on events.
- **`persist`**: `LifecycleObserver` / `LogObserver` consume events as observers, persisting task lifecycle and logs (each internally holds `LifecycleInlet` / `LifecycleSpout` and `LogInlet` / `LogSpout`).
- **`assembly`**: When a single node runs independently, `run_local_resources` assembles `MetricsObserver` / `LifecycleObserver` / `LogObserver` and drives the node's `tickers` hub together with the clock.
- **`ticker`**: Nodes hold a `TickHub` (`add_ticker` / `get_tickers`); when running independently it is driven by the assembly layer's `TickClock`, and when participating in graph scheduling it is collected into the graph-level hub.

## Notes

1. **Base classes are not public API**: `BaseTaskNode` and `TaskDispatch` do not appear in `__all__`. If custom node behavior is needed, please inherit from `TaskExecutor` and override `process_task_success`.
2. **Entry layer consistency**: The above three symbols can also be `import`ed directly from the top-level `celestialflow` package entry (`docs/en/src/__init__.md`).
3. **Lifecycle**: All nodes' `start()` / `start_async()` are one-time calls; after execution completes, a new instance should be created rather than resetting for reuse.
