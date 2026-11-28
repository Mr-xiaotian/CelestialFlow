# demo/demo_utils.py

> 📅 Last Updated: 2026/11/26

## Objective

Provides shared task functions and helper utilities for the demo scripts under the `demo/` directory. This file is not part of any package and contains no classes; each demo reuses these functions directly via `from demo_utils import ...`.

## Relationship Between Functions and Demo Files

```mermaid
flowchart TD
    subgraph Utils["demo_utils.py functions"]
        direction TB
        Fib["fibonacci / fibonacci_async"]
        Sleep["sleep_1 / add_one_sleep"]
        Compute["square / add_offset / add_5 / add_10 / add_15"]
        Url["generate_urls / log_urls / download / parse<br/>and the *_sleep variants"]
        Download["download_to_file"]
        ETL["extract_record / transform_normalize<br/>transform_enrich / load_record"]
        Async["async_double / async_to_str"]
        Router["router_even"]
        Misc["no_op / sum_int"]
    end

    Fib --> Executor["demo_executor.py"]
    Fib --> Observer["demo_observer.py"]
    Fib --> Redis["demo_redis.py"]
    Sleep --> Structure["demo_structure.py"]
    Sleep --> Nodes["demo_nodes.py"]
    Sleep --> Web["demo_web.py"]
    Sleep --> Redis
    Compute --> Structure
    Url --> Nodes
    Download --> Redis
    ETL --> Graph["demo_graph.py"]
    Async --> Graph
    Router --> Nodes
    Misc --> Nodes
    Misc --> SkipDedup["demo_skip_dedup.py"]
    Misc --> Redis
```

> The diagram only shows the main dependencies; `add_offset` is only used indirectly by `add_5` / `add_10` / `add_15`, and the pure-logic versions `generate_urls` / `log_urls` / `download` / `parse` are called by the corresponding `*_sleep` variants.

## General Computation Functions

| Function | Behavior |
|------|------|
| `fibonacci(n)` | Synchronous iterative Fibonacci, time complexity O(n); `n <= 0` throws `ValueError`, `n == 1 or n == 2` returns `1` |
| `fibonacci_async(n)` | Asynchronous iterative version with the same algorithm; every 8 rounds it yields the event loop with `await asyncio.sleep(0)` |
| `no_op(n)` | Returns the input as-is, commonly used for `TaskSplitter` or nodes that need to pass tasks through |
| `sum_int(num)` | Sums an iterable of integers |
| `square(x)` | Returns `x * x` after `sleep(1)`, used to simulate time-consuming tasks |
| `add_offset(x, offset=10)` | First checks `x > 30` and throws `ValueError`, then `sleep(1)`, and returns `x + offset` |
| `add_5` / `add_10` / `add_15` | Call `add_offset` with `offset=5` / `10` / `15` respectively |

## Sleep Variants

- `sleep_1(n)`: Returns `n` as-is after `sleep(1)`, used to keep cyclic graphs flowing.
- `add_one_sleep(n)`: Returns `n + 1` after `sleep(1)`; `n > 30` and `n == 0` throw `ValueError`. Although the source also has an `n is None` branch at the end, `None` throws `TypeError` first at the `n > 30` comparison, so that branch is effectively unreachable.

## URL Processing Functions (for demo_nodes)

Pure-logic versions:

- `generate_urls(x)`: Returns 1~4 tuples of the form `url_{x}_{i}`.
- `log_urls(data)`: Throws `ValueError` when `data == ("url_1_0", "url_1_1")`, otherwise returns `Logged({data})`.
- `download(url)`: Throws `ValueError` when the URL contains `url_3`, otherwise returns `Downloaded({url})`.
- `parse(url)`: Extracts all digits from the URL and concatenates them into an integer; throws `ValueError` when the result is even or a multiple of 3 (0 is even, so it throws too).

The `*_sleep` variants first `sleep(random.randint(4, 6))`, then call the corresponding pure-logic version:

- `generate_urls_sleep`
- `log_urls_sleep`
- `download_sleep`
- `parse_sleep`

`download_to_file(task: tuple[str, str])` receives `(url, file_path)`:

1. Downloads with `requests.get(url, timeout=10)` and calls `raise_for_status()`;
2. Automatically creates the parent directory of the target file;
3. Writes the file in binary mode;
4. Returns `"Downloaded {url} → {file_path}"`.

Any exception is wrapped as `RuntimeError("Download failed: ...")`.

## ETL Simulation Functions (for demo_graph)

| Function | Behavior |
|------|------|
| `extract_record(raw_id)` | After `sleep(0.5)`, produces `{"id": raw_id, "value": raw_id * 10, "label": "item_{raw_id}"}` |
| `transform_normalize(record)` | After `sleep(0.3)`, adds `normalized = value / 100.0` |
| `transform_enrich(record)` | After `sleep(0.3)`, adds `category = "even" / "odd"` |
| `load_record(record)` | After `sleep(0.2)`, returns `"Saved record #{id} (category=...)"` |

## Async Helper Functions (for demo_graph)

- `async_double(n)`: Returns `n * 2` after `await asyncio.sleep(0.3)`.
- `async_to_str(n)`: Returns `f"result={n}"` after `await asyncio.sleep(0.2)`.

## Routing Helper Functions

- `router_even(n)`: Routing function for the `TaskRouter` demo. Returns `{"StageA": n}` for even numbers and `{"StageB": n}` for odd numbers.

## How to Run

This file is a shared module and is not run directly. Since it is not inside any package, it must be imported while in the `demo/` directory:

```bash
cd demo
python -c "from demo_utils import fibonacci, router_even; print(fibonacci(10)); print(router_even(4))"
```

Output:

```text
55
{'StageA': 4}
```

## Notes

1. **For demo use only**: There is no corresponding copy under `tests/`, and no test references this module; do not depend on these demo functions in unit tests.
2. **`requests` network dependency**: `download_to_file` requires external network access and is unusable in isolated network environments.
3. **The download path is decided by the caller**: `download_to_file`'s path comes from its input, and missing parent directories are created automatically; `demo_redis.py` passes a relative path `temp/download/...`.
4. **Random sleep**: The `*_sleep` URL variants wait a random 4~6 seconds each time, so a full run of `demo_nodes.py` may last tens of seconds.

## Dependencies

- `requests`
