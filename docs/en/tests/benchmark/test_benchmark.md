# tests/benchmark/test_benchmark.py

> 📅 Last Updated: 2026/11/26

## Purpose

Validates the `benchmark_graph` and `benchmark_executor` benchmark functions in `celestialflow.benchmark.util_benchmark`, ensuring they output a complete execution time matrix across the `serial` / `thread` / `async` modes.

## Core Test Objects

- `benchmark_graph`: Accepts synchronous and asynchronous `TaskGraph` instances and benchmarks them across the `graph_mode × execution_mode` 3×3 combinations.
- `benchmark_executor`: Accepts synchronous and asynchronous `TaskExecutor` instances and benchmarks them across the three values of `execution_mode`.
- `TaskGraph`: Constructed via `set_nodes([TaskExecutor(...)])` to build a minimal runnable graph; the node type is `TaskExecutor`.
- `TaskExecutor`: Used to construct the minimal runnable synchronous/asynchronous executor.

## Test Coverage Matrix

| Test Class | Case | Coverage Target |
|--------|------|----------|
| `TestBenchmarkGraph` | `test_benchmark_graph_covers_all_nine_combinations` | `benchmark_graph` returns a 3×3 graph/execution combination matrix |
| `TestBenchmarkExecutor` | `test_benchmark_executor_returns_execution_modes` | `benchmark_executor` returns a uniform `execution_modes` column order |

## Key Test Scenarios

### `test_benchmark_graph_covers_all_nine_combinations`

- Constructs a sync graph `sync_graph` (`TaskGraph("sync_graph")` + `set_nodes([TaskExecutor("s", add_one, execution_mode="serial")])`).
- Constructs an async graph `async_graph` (`TaskGraph("async_graph", graph_mode="async")` + `set_nodes([TaskExecutor("s", async_add_one, execution_mode="async")])`).
- Calls `await benchmark_graph(sync_graph, async_graph, {"s": [1, 2, 3]})` with `{"s": [1, 2, 3]}` as the initial tasks.
- Asserts:
  - The returned dictionary's `graph_modes` equals `["serial", "thread", "async"]`.
  - `execution_modes` equals `["serial", "thread", "async"]`.
  - `use_time` is a 2D list of 3 rows by 3 columns.

### `test_benchmark_executor_returns_execution_modes`

- Constructs a sync executor `sync_executor` (`execution_mode="serial"`, sync function `add_one`) and an async executor `async_executor` (`execution_mode="async"`, async function `async_add_one`).
- Calls `await benchmark_executor(sync_executor, async_executor, [1, 2, 3])` with `[1, 2, 3]` as the task list.
- Asserts:
  - The returned dictionary's `execution_modes` equals `["serial", "thread", "async"]`.
  - `use_time` is a 2D list of 3 rows by 1 column (one result per `execution_mode`).

```mermaid
flowchart LR
    A[Construct sync/async graphs<br/>TaskGraph.set_nodes] --> B[benchmark_graph]
    B --> C["graph_modes × execution_modes<br/>3×3 use_time matrix"]

    D[Construct sync/async executors] --> E[benchmark_executor]
    E --> F["execution_modes<br/>3×1 use_time matrix"]
```

## How to Run

```bash
# Run all
pytest tests/benchmark/test_benchmark.py -v

# Run graph benchmark tests only
pytest tests/benchmark/test_benchmark.py -k "graph" -v

# Run executor benchmark tests only
pytest tests/benchmark/test_benchmark.py -k "executor" -v
```

## Important Details

- `benchmark_graph` internally expands to 9 independent execution combinations by the cartesian product of `graph_mode` × `execution_mode`, and uses `clone_graph` to copy the graph structure to avoid mutual interference. `clone_graph` supports graphs composed of `TaskExecutor` / `TaskSplitter` / `TaskRouter`, and raises `ConfigurationError` for other node types.
- `benchmark_executor` only takes the cartesian product along the `execution_mode` dimension (3 execution modes), and uses `clone_node` to copy the executor (the clone does not share the original executor's observers, queues, or event client).
- Both tests are decorated as asynchronous coroutines via `pytest.mark.asyncio`, with `await` triggering the benchmark loop and waiting for completion.

## Notes

- Benchmark tests require the `celestialflow.benchmark` dependency. The actual implementations of the clone and benchmark utilities are located at `src/celestialflow/benchmark/util_clone.py` and `src/celestialflow/benchmark/util_benchmark.py` respectively.
- The tests in this file only verify the structural integrity of the returned matrix, and do not assert on specific timing values.
