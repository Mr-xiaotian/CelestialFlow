# bench/bench_http_grpc.py

> 📅 Last Updated: 2026/11/26

## Objective

Quantitatively compare the performance overhead of the CelestialTree event tracking system under different transport protocols (not connected / HTTP / gRPC), helping users make trade-offs between high-precision tracing and minimal latency.

## Test Content

| Scenario | Description |
|------|------|
| `bench_no_ctree` | Does not call `chain.set_ctree()`, using the nodes' default `LocalEventClient` (no network, event IDs generated locally), as baseline |
| `bench_http_ctree` | Reports events to CelestialTree via `CelestialTreeClient(transport="http")` |
| `bench_grpc_ctree` | Reports events to CelestialTree via `CelestialTreeClient(transport="grpc")` |

All three scenarios share the same graph structure:

```python
from typing import Any

from celestialflow import TaskChain, TaskSplitter, TaskExecutor


def no_op(n: Any) -> Any:
    return n

task_splitter = TaskSplitter("splitter", no_op)
process_node = TaskExecutor(
    "ProcessNoOp", no_op, execution_mode="thread", max_workers=50
)
chain = TaskChain("bench_xxx", [task_splitter, process_node])
```

- **Graph structure**: Simple chain of `TaskSplitter → TaskExecutor`
- **Tasks**: `no_op` identity function, input is `{"splitter": [range(10_000)]}`
- **Config**: `TaskSplitter` uses the default `execution_mode="serial"` (serial expansion); `TaskExecutor` explicitly sets `execution_mode="thread"`, `max_workers=50`
- **Timing**: `start_perf = time.perf_counter()` before `chain.run()`, `end_time = time.perf_counter()` after it, then `print(f"{scenario name}: {end_time - start_perf}")` directly, with no multi-round statistics

## Key Configuration

- `ctree_host`, `ctree_http_port`, `ctree_grpc_port` are read from `.env` via `load_dotenv()`, with defaults `127.0.0.1`, `7777`, `7778` respectively
- `bench_no_ctree` does not call `chain.set_ctree()` at all, so each node in the graph keeps the `LocalEventClient` it had at initialization

## Potential Issues

1. **CelestialTree service not running**: Under HTTP/gRPC scenarios, if the server is unavailable, the test will directly throw a connection exception.
2. **Network latency dominates results**: Since tasks are `no_op` (near-zero computation), measured time differences are almost entirely from network RTT of event reporting and cannot reflect real proportions in CPU-intensive scenarios.
3. **HTTP connections not reused**: The current implementation may create a new HTTP connection for each event report; using a connection pool (e.g., `requests.Session`) would significantly improve HTTP performance.
4. **gRPC cold start**: gRPC's first call requires TLS/handshake negotiation, which may manifest as higher latency in short tasks.

## Benchmark Results (Measured)

> 🟢 All timing data in the tables of this section is historical measured data and cannot be verified from source code; manual confirmation is required.

### Historical Results - Local CelestialTree (date not recorded)

> Environment: Windows, Python 3.10, TaskSplitter → TaskExecutor chain, processing `range(1e4)`
> External Service: local CelestialTree (HTTP + gRPC)

| Scenario | Time | Overhead vs Baseline |
|------|------|------------------|
| **no ctree** (baseline) | 4.14s | — |
| **http ctree** | 9.46s | +129% |
| **grpc ctree** | 9.25s | +124% |

**Key Takeaways**:
- HTTP and gRPC perform nearly identically in this scenario (difference < 2%)
- Event tracking introduces approximately **2.3x** total time increase (4.14s → 9.3s)
- Since tasks are `no_op` (zero computation), the overhead ratio is amplified; in CPU-intensive tasks, this ratio would be significantly lower
- gRPC did not show a clear advantage, likely because local network RTT is extremely low and HTTP connection reuse narrows the gap

### 2026/06/16 - Not rerun this round (external service unavailable)

> Note: When checking `127.0.0.1:7777` and `127.0.0.1:7778`, CelestialTree's HTTP / gRPC ports were both unavailable

- `bench_http_grpc.py` depends on a local CelestialTree service, so no new timing data is recorded this round
- Historical results can still be used as a reference for protocol overhead magnitude, but to obtain comparable data for the current version, the corresponding HTTP and gRPC server instances must be started first

## How to Run

```bash
python bench/bench_http_grpc.py
```

## Parameter Tuning

### Testing Specific Transport Modes Only

In `main()`, comment out unneeded modes:

```python
def main():
    bench_no_ctree()       # Test baseline only
    # bench_http_ctree()   # Skip HTTP
    # bench_grpc_ctree()   # Skip gRPC
```

### Adjusting Task Scale

Expanded from `range(10_000)` by `TaskSplitter`; can be modified larger or smaller:

```python
# Quick validation (few tasks)
range(100)

# High-load test
range(100_000)
```

### Adjusting Concurrent Worker Count

```python
# Modify inside the function
max_workers=20   # Reduce concurrency
# max_workers=100  # Increase concurrency
```

Run after modification:

```bash
python bench/bench_http_grpc.py
```

## Dependencies

- `celestialflow` (`TaskChain`, `TaskSplitter`, `TaskExecutor`)
- `celestialtree` (requires additional installation; available via `uv sync --group dev` in the source repository)
- `python-dotenv`
- External Service: CelestialTree (HTTP port + gRPC port)
