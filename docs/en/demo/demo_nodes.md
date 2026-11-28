# demo/demo_nodes.py

> 📅 Last Updated: 2026/11/26

## Objective

Demonstrates the use of structural special nodes in CelestialFlow: `TaskSplitter` (task splitting) and `TaskRouter` (task routing), as well as collaboration among multiple `TaskExecutor` nodes. Showcases graph structure capabilities including cyclic dependencies, batch splitting, and conditional dispatching.

## Demo Scenarios

### `demo_splitter_0`
Simulates a crawler workflow:

```mermaid
flowchart TD
    GenURLs["GenURLs<br/>Generate URL list"] -->|direct output| Logger["Logger<br/>Log crawl info"]
    GenURLs -->|direct output| Splitter["Splitter<br/>Split URL list into individual URLs"]
    Splitter -->|single URL| Downloader["Downloader<br/>Download resource"]
    Splitter -->|single URL| Parser["Parser<br/>Parse new URLs"]
    Parser -.->|loopback| GenURLs
```

- `GenURLs` → Generates URL list
- `Logger` → Logs crawl information
- `Splitter` → Splits URL list into individual URLs
- `Downloader` → Downloads resources
- `Parser` → Parses new URLs and loops back to `GenURLs`

**Graph structure**: Cyclic graph (`Parser → GenURLs`)

### `demo_splitter_1`
Demonstrates large batch splitting: the input `[range(5_000)]` is wrapped in a single task and passed to `TaskSplitter("Splitter", no_op)`, and the downstream `Process` receives and handles items one by one, avoiding loading too many tasks into memory at once. This scenario is currently not called by `__main__`.

> The scale is `5_000` rather than something larger because every task writes a lifecycle record (SQLite single-row commits run at about 6k records/s), and the spout's shutdown wait limit is 5 seconds.

### `demo_router_0`
Demonstrates `TaskRouter` dispatching tasks to different downstream nodes based on parity.

```mermaid
flowchart LR
    Origin["Origin<br/>sleep_1"] -->|"n"| Router["Router<br/>router=router_even"]
    Router -->|even n % 2 == 0| StageA["StageA<br/>thread | 2 workers"]
    Router -->|odd n % 2 != 0| StageB["StageB<br/>thread | 2 workers"]
```

Routing logic: The `Origin` stage only outputs the original input integer as-is; `TaskRouter` holds `router_even(n) -> dict[str, int]`, whose `func` returns a mapping from target names to tasks based on parity, and the framework dispatches the raw tasks accordingly to `StageA` (even) or `StageB` (odd).

## Key Configuration

- `demo_splitter_0`: All `TaskExecutor` nodes (`GenURLs` / `Logger` / `Downloader` / `Parser`) set `max_workers=4`, and the split function of `TaskSplitter("Splitter", no_op)` is `no_op`; afterwards `graph.set_graph_mode("thread")` and `graph.set_node_execution_mode("thread")` uniformly set the mode to `"thread"`
- `demo_splitter_1`: `TaskSplitter("Splitter", no_op)` handles the splitting, and `Process` uses `execution_mode="thread"`, `max_workers=50`, chained together by `TaskChain`
- `demo_router_0`: `Origin` / `StageA` / `StageB` all use `execution_mode="thread"` (`max_workers=4` / `2` / `2`), and `Router` is a `TaskRouter` node
- The source does not call `set_ctree()`; events use the default `LocalEventClient`

## Potential Issues

1. **Long runtime**: Each stage in `demo_splitter_0` contains 4-6 seconds of random sleep; full execution may exceed 1 minute.
2. **Contains a loopback, may not auto-terminate**: `demo_splitter_0` has a `Parser → GenURLs` loopback, and `graph.run(..., if_put_signal=False)` does not inject an automatic termination signal; some URLs keep producing new tasks and continue looping, so it is recommended to terminate manually with **Ctrl+C**.
3. **No assertions**: Demo script; does not verify result correctness.
4. **`demo_splitter_1` is scale-limited**: `range(5_000)` is split into 5000 downstream tasks, each writing a lifecycle record, so the runtime depends on disk I/O.

## How to Run

```bash
# Run the default demo (demo_splitter_0)
python demo/demo_nodes.py

# Modify __main__ to run other scenarios
# e.g., replace demo_splitter_0() with demo_router_0()
```

> **Note**: The current `__main__` only calls `demo_splitter_0()`; `demo_splitter_1()` is not called, and `demo_router_0()` is commented out in the source. You need to run them manually inside `__main__` or uncomment them to run.

## Expected Behavior

The source does not register `PrintObserver` for any node, and there are no `print` statements, so the terminal will only show the framework's own runtime logs and **will not print per-task details**.

### `demo_splitter_0` (Crawler workflow)

`GenURLs` generates URL tuples and sends them to both `Logger` and `Splitter`; `Splitter` uses `no_op` to split the tuples into individual URLs, handing them to `Downloader` and `Parser` respectively; `Parser`'s results loop back to `GenURLs`. Because the graph is cyclic and no termination signal is injected, the process usually does not end by itself and requires **Ctrl+C**. Each `*_sleep` function waits a random 4~6 seconds, so a full run may exceed 1 minute.

### `demo_router_0` (Parity routing)

`Origin` uses `sleep_1` to return the integers of `range(20)` as-is; `Router` calls `router_even`, with even tasks entering `StageA` and odd tasks entering `StageB`. This graph is a DAG, and `graph.run(...)` uses the default `if_put_signal=True`, so it ends automatically after processing the 20 tasks.

### `demo_splitter_1` (Large batch splitting)

`[range(5_000)]` enters `Splitter` as a single task and is split into 5000 integers handed to `Process` (`no_op`) for processing; there is likewise no per-task printing.

## Dependencies

- `celestialflow` (`TaskGraph`, `TaskExecutor`, `TaskChain`, `TaskSplitter`, `TaskRouter`)
- `demo_utils`
