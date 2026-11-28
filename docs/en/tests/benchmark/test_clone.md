# tests/benchmark/test_clone.py

> 📅 Last Updated: 2026/11/26

## Purpose

Validates `clone_node` and `clone_graph` in `celestialflow.benchmark.util_clone`, ensuring that cloned nodes / task graphs are equivalent to the originals in attributes, structure, and event client while remaining independent of them. The tests cover the three built-in framework node types (`TaskExecutor` / `TaskSplitter` / `TaskRouter`), as well as graph structures such as disconnected nodes, source-free cyclic graphs, and mixed built-in node types.

## Core Test Objects

- `clone_node`: Clones a single built-in task node and returns a new instance of the same type.
  - Preserves `name`, `func` (the same function object), `execution_mode`, `max_workers`, `max_retries`, `max_queue_size`, `max_info`, `skip_func`.
  - Copies the retry exception tuple via `set_retry_exceptions(*node.retry_exceptions)`.
  - The clone does not reuse the original node's observers, queues, or event client.
- `clone_graph`: Clones a whole `TaskGraph`.
  - Iterates `graph.get_nodes()` (i.e. all nodes registered in the graph) and calls `clone_node` on each, so disconnected components are also fully copied.
  - Preserves the graph name, `graph_mode`, and all edges.
  - Generates the event client via `clone_event_client(graph.ctree_client)`; the default `LocalEventClient` yields a new instance (the tests assert that the two objects differ), while other `EventClient` implementations currently reuse the same instance directly.
  - Supports only `TaskExecutor` / `TaskSplitter` / `TaskRouter`, and raises `ConfigurationError` for other node types.
- `LocalEventClient`: The default local client used by `TaskGraph` when no event client is set explicitly, used to verify the event bus independence of cloned graphs.

## Key Test Scenarios

### `clone_node` on the three built-in node types

- **`TaskExecutor`**: After cloning, `name` / `func` / `execution_mode` match; the clone is a different object; modifying the clone's `execution_mode` does not affect the original.
- **`TaskSplitter`**: The clone is still a `TaskSplitter`, preserving the core attributes and `retry_exceptions`.
- **`TaskRouter`**: The clone is still a `TaskRouter`, preserving the core attributes and `retry_exceptions`.

### `clone_node` as a graph node

Reuses the same set of assertions (attributes match, objects are independent, modifications do not affect each other) to confirm that `clone_node` behaves identically in the graph-node context.

### `clone_graph` structure and independence

- Simple DAG (`A → B → C`): after cloning, source nodes, the `OrderGraph` node set, and the out-edge adjacency list are all consistent.
- Modifying the `execution_mode` of node `A` in the cloned graph does not affect node `A` in the original graph.
- The default `LocalEventClient` remains instance-independent after cloning.

### `clone_graph` edge-case structures

- **Disconnected nodes**: with `A → B` and `C` isolated, the cloned graph still contains `A`, `B`, and `C`, and the out-edges of `C` are an empty list.
- **Source-free cyclic graph**: the `A ↔ B` cycle with `graph_mode="thread"` has no source nodes, and the cloned graph still preserves `graph_mode`, the node set, and the bidirectional edges.
- **Mixed built-in nodes**: after cloning `TaskSplitter → TaskRouter → [TaskExecutor, TaskExecutor]`, each node type and edge relationship remains unchanged.

## Test Coverage Matrix

| Test Function | Coverage Goal |
|----------|----------|
| `test_clone_node_executor_same_attributes` | Key attributes match after cloning `TaskExecutor` |
| `test_clone_node_executor_different_object` | Clone returns a new object |
| `test_clone_node_executor_independent` | Modifying the clone does not affect the original executor |
| `test_clone_node_splitter_same_attributes` | `TaskSplitter` type, attributes, and retry configuration match |
| `test_clone_node_router_same_attributes` | `TaskRouter` type, attributes, and retry configuration match |
| `test_clone_graph_node_same_attributes` | The clone preserves the core attributes when used as a graph node |
| `test_clone_graph_node_different_object` | Returns an independent object when used as a graph node |
| `test_clone_graph_node_independent` | Modifying the clone does not affect the original node when used as a graph node |
| `test_clone_graph_structure` | DAG structure, source nodes, `OrderGraph` nodes and edges are consistent |
| `test_clone_graph_independent` | Modifying cloned graph nodes does not affect the original graph |
| `test_clone_graph_creates_independent_local_event_client` | Local event client instances are independent |
| `test_clone_graph_keeps_disconnected_nodes` | Disconnected nodes are also fully cloned |
| `test_clone_graph_keeps_cycle_without_source_nodes` | A thread-mode source-free cyclic graph can be cloned |
| `test_clone_graph_keeps_builtin_node_types` | Mixed built-in node types and edge structure remain unchanged |

```mermaid
flowchart LR
    G["TaskGraph<br/>all registered nodes"] --> CN["clone_node<br/>TaskExecutor / TaskSplitter / TaskRouter"]
    CN --> CG["clone_graph<br/>set_nodes + connect"]
    CG --> EC["clone_event_client<br/>independent event client"]
    CG --> OUT["identical structure<br/>independent objects"]
```

## How to Run

```bash
# Run all
pytest tests/benchmark/test_clone.py -v

# Run single-node clone tests only
pytest tests/benchmark/test_clone.py -k "clone_node" -v

# Run graph clone tests only
pytest tests/benchmark/test_clone.py -k "clone_graph" -v

# Run splitter / router clone tests only
pytest tests/benchmark/test_clone.py -k "splitter or router" -v
```

## Performance Reference

| Test Class | Duration |
|--------|------|
| `TestUtilClone` | Sub-second (pure in-memory object construction, no I/O) |

## Important Details

- After cloning a graph, the `OrderGraph` returned via `get_order_graph()` is used to verify the node set and out-edge adjacency list; accessing `get_source_nodes()` also triggers `_build_analysis` on the cloned graph.
- `clone_graph` no longer relies on traversing source nodes but starts from `graph.get_nodes()`, so isolated nodes and source-free cyclic graphs can all be copied.
- The cloned graph rebuilds all edges: it iterates `graph.order_graph.out_edges`, skips empty adjacency lists, and reconnects with the cloned nodes via `connect()`.
- The `LocalEventClient` independence verification ensures the cloned graph has its own event bus, avoiding runtime state interference; node cloning likewise does not copy observers, preventing observers with counters from counting twice across two graphs.

## Notes

- Clone utilities are used internally by `benchmark_graph` / `benchmark_executor` to duplicate graphs or nodes, isolating the execution state of different `graph_mode × execution_mode` combinations.
- A historical comment is retained at the end of the source file, pointing to the no-longer-existing `tests/utils/test_utils_clone.py`; please rely on the `pytest` commands above.
- Related implementation is in `src/celestialflow/benchmark/util_clone.py`.
