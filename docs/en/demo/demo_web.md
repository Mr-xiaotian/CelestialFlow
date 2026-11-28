# demo/demo_web.py

> 📅 Last Updated: 2026/11/26

## Objective

This file contains two demos: `demo_forest()` (two mutually unconnected DAG components within the same `TaskGraph`) and `demo_topology_topology()` (a 6-layer complex task graph with fan-out/fan-in, `TaskSplitter`, and `TaskRouter`).

Both entry points read the module-level `REPORT_URL`: the default is `None`, in which case they run offline with `report=None`; after setting it to `"http://localhost:5005"`, `graph.run(..., report=ReportConfig(REPORT_URL))` pushes status, structure, errors, and lifecycle data to celestialflow-web.

## Demo Scenarios

### Forest (`demo_forest`)

Two mutually non-interfering DAG components coexist in the same `TaskGraph`:

```mermaid
flowchart LR
    subgraph Tree1["Tree 1"]
        node_a["node_a"] --> node_c["node_c"]
        node_b["node_b"] --> node_d["node_d"]
        node_c --> node_e["node_e"]
        node_d --> node_e
    end
    subgraph Tree2["Tree 2"]
        node_f["node_f"] --> node_g["node_g"]
        node_f --> node_h["node_h"]
        node_g --> node_i["node_i"]
        node_h --> node_j["node_j"]
    end
```

- Tree 1: `node_a → node_c → node_e`, `node_b → node_d → node_e`
- Tree 2: `node_f → node_g → node_i`, `node_f → node_h → node_j`
- All nodes use `add_one_sleep` (`execution_mode="thread"`, `max_workers=2`), with graph mode `graph_mode="thread"`
- Initial tasks are injected into `node_a` (`1..10`), `node_b` (`11..20`), and `node_f` (`21..30`)
- Whether to report at runtime is decided by `REPORT_URL`: `graph.run(init_tasks, report=ReportConfig(REPORT_URL) if REPORT_URL else None)`

### Complex Topology (`demo_topology_topology`)

> The graph name of this demo is `demo_web_topology`, and the function name is `demo_topology_topology`.

```mermaid
flowchart LR
    Ingest["Ingest<br/>thread | 4"] --> Normalize["Normalize<br/>thread | 4"]
    Ingest --> Validate["Validate<br/>thread | 4"]
    Normalize --> Splitter["Splitter<br/>subgraph"]
    Validate --> Splitter
    Splitter --> Router["Router<br/>rhombus"]
    Router --> StageA["StageA<br/>serial"]
    Router --> StageB["StageB<br/>thread | 3"]
    Router --> StageC["StageC<br/>thread | 3"]
    StageA --> Collect["Collect<br/>serial"]
    StageB --> Collect
    StageC --> Collect
```

ASCII supplementary diagram:

```
Ingest ──┬── Normalize ──┐
         └── Validate ───┴── Splitter ── Router ──┬── StageA ──┐
                                                  ├── StageB ──┴── Collect
                                                  └── StageC ──┘
```

- `Ingest` → Injects 24 seed tasks (thread mode, 4 workers)
- `Normalize` → Normalizes and scales task values; `7` fails 3 times in a row and then **fails after retries are exhausted**, while `11` fails once and then succeeds on retry (thread mode, 4 workers, `max_retries=2`)
- `Validate` → Validates tasks; `11` directly throws a **non-retryable** `RuntimeError` (thread mode, 4 workers)
- `Splitter` → Splits the iterable results passed in from upstream into individual items (each task is split into 2~3 items)
- `Router` → Dispatches items to `StageA` / `StageB` / `StageC` by `item % 3`; the three downstream edges have different transfer volumes
- `StageA` (serial) / `StageB`, `StageC` (thread, 3 workers) → three parallel processing branches
- `Collect` → Aggregates the outputs of the three stages (serial)

**Graph structure**: DAG, multi-layer fan-out/fan-in + split + route
**Graph mode**: `graph_mode="thread"`, with serial / thread execution modes mixed inside nodes

## How Reporting Works

Reporting is enabled by explicitly passing `ReportConfig` at the run entry point; the framework does not implicitly read reporting settings from the host project's configuration file. The demo controls whether to report through a module-level variable:

```python
from celestialflow import ReportConfig

# Top of the file
REPORT_URL: str | None = None  # Change to "http://localhost:5005" to enable reporting

# Inside both demos
graph.run(init_tasks, report=ReportConfig(REPORT_URL) if REPORT_URL else None)
```

- `ReportConfig` is exported at the `celestialflow` package level; the constructor argument `url` must be an address starting with `http` / `https`; validation happens at construction (an invalid address raises `ConfigurationError`), and a trailing `/` is stripped.
- When `REPORT_URL` is `None` (the default), `report=None` is passed, meaning no reporting; both demos can still run independently without a web service.
- Constructing `ReportConfig()` without a `url` uses the default address `http://127.0.0.1:5005`.

The reporting code in `demo_topology_topology` is exactly the same as in `demo_forest`:

```python
seeds = [*range(1, 21), 3, 5, 8, 12]
graph.run({"Ingest": seeds}, report=ReportConfig(REPORT_URL) if REPORT_URL else None)
```

## What Can Be Observed on the Web

| Dimension | Observation Content |
|------|---------|
| Structure graph | A nine-node multi-layer topology; `Splitter` is displayed as a subgraph and `Router` as a rhombus; with edge labels enabled, you can observe the cumulative/incremental transfer volume of each edge |
| Node status cards | Each node's in-progress/success/failure counts, along with the different execution modes (serial / thread) and parallelism |
| Error logs | Two kinds of errors: `Normalize`'s `ValueError` (fails after retries) and `Validate`'s `RuntimeError` (non-retryable) |
| Progress bars | The proportion of segments such as success / failure / skip |
| Lifecycle | Retry counts (`retry_times`) persisted along with failure records |

## Key Configuration

- Each node explicitly specifies its execution mode via `TaskExecutor(..., execution_mode="thread" | "serial")`
- `normalize.set_retry_exceptions(ValueError)` specifies retryable exceptions; `max_retries=2` provides two retry opportunities
- `Ingest` injects 24 seed tasks, of which `3`, `5`, `8`, and `12` duplicate earlier seed values; since the demo does not configure `skip_func`, these duplicate values are not deduplicated and still enter each node as ordinary tasks
- The graph mode is `graph_mode="thread"`, allowing mixed execution modes inside nodes
- Whether to report is controlled by the module-level `REPORT_URL`; the default `None` means fully offline

## Key Implementation

- `make_flaky(fail_map)`: Builds a task function that "raises `ValueError` for the first `fail_map[n]` times, then succeeds", used to create retryable failures (`Normalize` uses `{11: 1, 7: 3}`).
- `make_stage_task(prefix)`: Builds a stage task function that returns `f"{prefix}({x})"`.
- `split_task(items)`: Returns the iterable as-is after `sleep(0.03)`, leaving it to `TaskSplitter` to split item by item.
- `route_task(item)`: Returns `{"StageA"|"StageB"|"StageC": item}` based on `item % 3`, leaving it to `TaskRouter` for dispatch.
- `ingest_task` / `validate_task` / `collect_task`: Correspond to the injection, validation, and collection stages respectively; `validate_task` throws a non-retryable `RuntimeError` when `n % 11 == 0`.

## Potential Issues

1. **No assertions**: Demo script; does not verify result correctness.
2. **Task functions include sleep**: Sleep across stages ranges from 0.02s (`route_task`) to 1s (`ingest_task`); full execution is expected to take tens of seconds.
3. **Reporting is optional**: By default `REPORT_URL=None`, so no web service is contacted. If you set it to `http://localhost:5005` without starting celestialflow-web, both reporting and injection pulling will fail, and connection error tracebacks will appear in the console (the push thread and the ticker will catch and print them, without affecting task execution); to run fully offline, just keep `REPORT_URL=None`.
4. **Failures in the Normalize / Validate nodes**: `Normalize`'s `7` and `Validate`'s `11` create failure paths; the script does not depend on external services at startup and can run independently.

## How to Run

```bash
python demo/demo_web.py
```

`__main__` runs `demo_forest()` and `demo_topology_topology()` in sequence; the two execute independently.

> By default it runs offline, so no service needs to be started. To observe the web dashboard, first change `REPORT_URL` at the top of the file to `"http://localhost:5005"` and start celestialflow-web.

## Expected Behavior

Neither demo **prints** a per-node count summary to the terminal; when run locally the terminal will only show the framework's own logs. If `REPORT_URL` is set and the web service is unavailable, connection error tracebacks will also appear. Execution results can be observed on the celestialflow-web dashboard:

```
Ingest → Normalize / Validate → Splitter → Router → StageA / StageB / StageC → Collect
```

> By default (`REPORT_URL=None`) the script only completes local computation and produces no reporting data.

## Dependencies

- `celestialflow` (`TaskGraph`, `TaskExecutor`, `TaskSplitter`, `TaskRouter`, `ReportConfig`)
- `demo_utils` (`add_one_sleep`)
- Python standard library: `time`, `typing`, `collections.abc`
- External service: celestialflow-web (only needed when `REPORT_URL` is not `None`)
