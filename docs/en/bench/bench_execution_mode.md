# bench/bench_execution_mode.py

> 📅 Last Updated: 2026/11/26

## Objective

Compare the performance differences of `TaskExecutor` across three execution modes (`serial`, `thread`, `async`) when handling CPU-intensive tasks (Fibonacci) and I/O-intensive tasks (sleep). Uses the framework's built-in `benchmark_executor` tool for unified comparison output.

## Test Content

### `bench_executor_fibonacci`
- **Tasks**: Compute Fibonacci sequence, input is `list(range(25, 32)) + [0, 27, None, 0, ""]` (12 tasks, including 4 boundary error cases)
- **Config**: `max_workers=6`, `max_retries=1`, retry on `ValueError`
- **Compared Modes**: `serial`, `thread`, `async`

Both Fibonacci implementations use the **same iterative O(n) algorithm** for fair comparison:

```python
# Sync version — iterative, O(n)
def fibonacci(n):
    ...
    prev, curr = 1, 1
    for _ in range(3, n + 1):
        prev, curr = curr, prev + curr
    return curr

# Async version — iterative + coroutine yield every 8 rounds, O(n)
async def fibonacci_async(n):
    ...
    prev, curr = 1, 1
    for i in range(3, n + 1):
        prev, curr = curr, prev + curr
        if i % 8 == 0:
            await asyncio.sleep(0)  # Yield to event loop
    return curr
```

The only difference is that `fibonacci_async` has an `await` yield point every 8 iterations, which is an inherent cooperative scheduling characteristic of the async execution mode.

### `bench_executor_sleep`
- **Tasks**: Pure sleep of 1 second (simulating I/O wait); sync and async versions behave identically
- **Config**: `max_workers=6`, `max_retries=0`
- **Compared Modes**: `serial`, `thread`, `async`

## Key Parameters

| Parameter | Value | Description |
|------|-----|------|
| `max_workers` | 6 (CPU) / 6 (I/O) | Concurrent worker count |
| `max_retries` | 1 (CPU) / 0 (I/O) | Retry count |

## Potential Issues

1. **CPU-intensive tasks constrained by GIL**: Python's GIL restricts only one thread to execute Python bytecode at a time. In `thread` mode, even with 6 workers, most of the pure computation time is still serialized by the GIL.
2. **`asyncio` event loop conflict**: `main()` uses `asyncio.run()`, which will error in Jupyter or environments with an existing event loop.
3. **`benchmark_executor` output format**: This tool calls `clone_node()` to copy the template executor, then for each copy calls `set_execution_mode(mode)` in turn and repeatedly runs the same batch of tasks, finally printing `Use time:<table>`; total time ≈ number of modes × single-round time, and the single-round time is determined jointly by the `max_workers` concurrency level and the per-task time (`serial` is approximately number of tasks × per-task time, while `thread`/`async` overlap execution within the concurrency limit). The `async` mode uses the passed-in `executor_async` template, while the other modes use the synchronous template.

## How to Run

```bash
python bench/bench_execution_mode.py
```

## Parameter Tuning

### Running a Specific Test Scenario

In `bench/bench_execution_mode.py`'s `main()`, you can selectively run:

```python
async def main():
    await bench_executor_fibonacci()
    await bench_executor_sleep()
```

```bash
# Run after modification
python bench/bench_execution_mode.py
```



### Customizing Input Range

Fibonacci test inputs are defined in the `bench_task_1` list inside the function; you can modify the task list:

```python
# Test small values only (quick validation)
bench_task_1: list[Any] = [10, 15, 20]

# Expand range
bench_task_1: list[Any] = list(range(20, 35))
```

## Benchmark Results (Measured)

> 🟢 All timing data in the tables of this section is historical measured data and cannot be verified from source code; manual confirmation is required.

### Historical Results - Windows execution mode comparison (date not recorded)

> Environment: Windows, Python 3.10

#### Scenario 1: Fibonacci (CPU-intensive)
Input of 12 tasks (including 4 boundary errors: two `0`s and `None`, `""` all trigger exceptions), max_workers=6, max_retries=1. All three modes use the **same iterative O(n) algorithm**.

| Mode | Time | Description |
|------|------|------|
| serial | 0.0065s | Single-thread sequential execution, pure computation with no scheduling overhead |
| thread | 0.0048s | 6 threads concurrent, constrained by GIL, limited improvement |
| async | 0.0062s | Coroutine concurrency, await yield points in iterations allow concurrency but still limited by pure computation nature |

> 🟢 All three modes are in the same order of magnitude (~5-6ms). Thread is slightly faster because GIL still offers small concurrency windows between high-frequency iteration yield points; async's `await` yield points introduce minimal coroutine scheduling overhead. Overall differences are in microseconds — CPU-intensive tasks see no significant speedup in any mode.

#### Scenario 2: sleep_1 (I/O-intensive)
Input of 6 tasks, each sleeping 1 second, max_workers=6. Sync and async sleep behavior is consistent, so comparison results directly reflect execution mode differences.

| Mode | Time | Description |
|------|------|------|
| serial | 6.010s | Sequential sleep, total ≈ 6 × 1s |
| thread | 1.006s | 6 threads parallel, total ≈ 1s + scheduling overhead |
| async | 1.009s | Coroutine parallel, essentially on par with thread |

**Key Takeaways**:
- **I/O-intensive tasks**: Both thread and async achieve near-theoretical optimal parallelism (~6x speedup), with negligible difference between them
- **CPU-intensive tasks**: All three modes are in the same order of magnitude. Pure computation tasks are constrained by Python's GIL — thread offers no significant advantage; async can be concurrent at coroutine yield points but the overall improvement is limited
- The core criterion for choosing an execution mode is **task nature**: thread/async for I/O waiting, consider GIL impact for pure computation (or consider multiprocessing)

### 2026/06/16 - Local retest

> Environment: Windows, current code version, ran `bench/bench_execution_mode.py` directly

#### Scenario 1: Fibonacci (CPU-intensive)

| Mode | Time |
|------|------|
| serial | 0.2191s |
| thread | **0.1432s** |
| async | 0.1456s |

#### Scenario 2: sleep_1 (I/O-intensive)

| Mode | Time |
|------|------|
| serial | 6.1359s |
| thread | **1.1359s** |
| async | 1.1485s |

**Supplementary conclusions for this round**:
- In the CPU scenario, `thread` and `async` are noticeably faster than `serial`, but the gap between them is small, suggesting that scheduling and computation mix is dominant at the current task scale
- In the I/O scenario, `thread` and `async` remain close to the theoretical parallel ceiling, both approximately **5.3x** faster than serial
- This retest aligns with historical conclusions: execution mode selection depends primarily on whether the task has parallelizable wait time

### 2026/08/18 - Local retest

> Environment: macOS, Python 3.14.3, current code version, ran `bench/bench_execution_mode.py` directly

#### Scenario 1: Fibonacci (CPU-intensive)

| Mode | Time |
|------|------|
| serial | 0.0004185s |
| thread | 0.0005510s |
| async | 0.0007913s |

#### Scenario 2: sleep_1 (I/O-intensive)

| Mode | Time |
|------|------|
| serial | 6.0200s |
| thread | 1.0064s |
| async | 1.0025s |

**Supplementary conclusions for this round**:
- In the CPU scenario, the current input scale is very small, so `serial` is actually the fastest; the extra scheduling overhead of `thread` and `async` has exceeded the concurrency benefit
- In the I/O scenario, `thread` and `async` are still close to the theoretical parallel ceiling, both compressing total time to about 1 second; `async` is slightly faster but the difference is negligible
- This round's results are much lower than the 2026/06/16 CPU data, mainly because the runtime environment switched from Windows to macOS (differences in single-core CPU performance, Python implementation details, etc.); the CPU benchmarks from the two rounds should not be directly compared in absolute terms

### 2026/09/23 - Local retest (Windows / Python 3.14.3)

> Environment: Windows, Python 3.14.3, command `uv run .\bench\bench_execution_mode.py`

#### Scenario 1: Fibonacci (CPU-intensive)

| Mode | Time | Relative to serial |
|------|------|------|
| serial | 0.0430s | 1.00x |
| thread | 0.0149s | **2.89x** |
| async | 0.0131s | **3.28x** |

#### Scenario 2: sleep_1 (I/O-intensive)

| Mode | Time | Relative to serial |
|------|------|------|
| serial | 6.0180s | 1.00x |
| thread | **1.0126s** | 5.94x |
| async | 1.0194s | 5.90x |

**Supplementary conclusions for this round**:
- **CPU scenario**: `thread` and `async` are about 2.9x and 3.3x faster than `serial` respectively. The source of the speedup here is not CPU parallelism, but **per-task framework overhead**: the largest `n` in `bench_task_1` is only 31, and the iterative algorithm needs only about 30 loops, so pure computation time is at the microsecond level; the measured time is therefore mainly composed of each task's metrics, log/lifecycle writes (funnel inlet), and the retry handling of the 4 error tasks. These overheads are I/O-like in nature, and `thread`/`async` can overlap them across workers, whereas `serial` can only bear them sequentially.
- In addition, `serial` is the first mode run in `benchmark_executor` and may additionally bear a one-time global spout/lifecycle initialization cost, which further widens its gap with the two subsequent modes. Therefore this round's CPU data **cannot** be read as "multithreading accelerated CPU computation".
- **I/O scenario**: Both `thread` and `async` are close to the theoretical optimum of 6x (5.94x / 5.90x respectively), basically matching the parallelism ceiling of 6 `max_workers`.
- This round `thread` is slightly faster than `async` (about 0.7%), the opposite of the 2026/08/18 macOS retest (where `async` was slightly faster); this is a **noise-level difference**, and the two can be regarded as equivalent in this scenario.
- When comparing with the 2026/08/18 macOS data, note that the environment switched from macOS back to Windows, and the absolute values of the CPU scenario are greatly affected by framework startup overhead, so the two rounds should not be compared directly.

## Dependencies

- `celestialflow` (`TaskExecutor`, `benchmark_executor`)
- Lines such as `# executor.add_observer(TaskProgress())` in the script are all commented out; no observer is currently enabled; `TaskProgress` is no longer present in the current source code, so these comments are only historical leftovers and should not be uncommented
