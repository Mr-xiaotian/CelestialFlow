# bench/bench_persist_spout.py

> 📅 Last Updated: 2026/11/26

## Objective

Evaluate the throughput ceiling of persistence-related `spout` instances in the "queue pre-populated with many records, only measuring background consumption and writes" scenario.

This script currently covers two targets:

- `LogSpout`
- `LifecycleSpout`

Where:

- `LogSpout` measures single-threaded log file write queue drain speed
- `LifecycleSpout` measures transaction throughput of SQLite lifecycle in "direct `commit()` after each valid change" mode

## Test Content

| Test Item | Description | Timing Scope |
|--------|------|----------|
| `LogSpout` | Pre-build `LogRecord` dataclass instances and push them into the queue, then start `spout` to drain the queue | `start()` to `stop()` |
| `LifecycleSpout` | Pre-build `InsertRecord` dataclass instances and push them into the queue, then start `spout` to drain the queue | `start()` to `stop()` |

The script uses the following model:

```text
preload queue -> start spout -> drain all queued records
```

Thus the test results are closer to "peak processing speed of the background writer"; they exclude both the cost of real-time data production by the caller and the cost of event translation by
`LogObserver` / `LifecycleObserver` and enqueueing via `LogInlet` / `LifecycleInlet.send()`.

```mermaid
flowchart LR
    Event["Event<br/>on_event"] --> Obs["LifecycleObserver / LogObserver"]
    Obs -->|"send(record)"| Inlet["LifecycleInlet / LogInlet<br/>inherits BaseInlet only"]
    Inlet --> Queue["queue.Queue"]
    Queue --> Spout["LifecycleSpout / LogSpout"]

    Bench["This benchmark<br/>builds dataclass directly"] -.->|"bypasses the first three stages"| Queue
```

In the production run chain, observers consume events, build records, and enqueue them through Inlets; this script instead pushes records directly into
`spout.get_queue()`, keeping only the queue + spout segment.

## Key Configuration

- `--log-count`: default `200_000`
- `--lifecycle-count`: default `20_000`
- `LogSpout` writes to `bench_task_logger.log` in a temporary directory
- `LifecycleSpout` writes to `bench_lifecycle.sqlite3` in a temporary directory
- The two spouts are respectively inherited by the `BenchLogSpout` / `BenchLifecycleSpout` subclasses from the source `LogSpout` / `LifecycleSpout`, and override `_before_start()` to point the output path at a temporary directory: `BenchLogSpout` opens a text file handle, while `BenchLifecycleSpout` establishes a SQLite connection via `connect_db()`
- The temporary directory is created by `tempfile.TemporaryDirectory()` (prefixes `cf_bench_log_` / `cf_bench_lifecycle_`) and is cleaned up automatically when the `with` block exits
- `LifecycleSpout` uses the current project implementation, i.e., "direct `commit()` after each valid change"
- The record models have all been switched to frozen dataclasses: `build_log_records()` produces `LogRecord(timestamp, level, message)`, and `build_lifecycle_insert_records()` constructs records as `InsertRecord(input_event_id=..., ts=..., node=..., task=...)`; the script pushes dataclass instances directly into `spout.get_queue()`, bypassing observers and Inlets
- `InsertRecord`'s `parent_ids` uses the default value `()`; to simulate inputs with lineage, pass a tuple of parent event IDs explicitly

## Output Metrics

`run_spout_bench()` returns and prints four metrics:

| Metric | Meaning |
|------|------|
| `records` | Number of records written in this run |
| `elapsed` | Total time from `spout.start()` to `spout.stop()` (seconds) |
| `throughput` | `len(records) / elapsed`, in records/s |
| `avg per record` | `elapsed / len(records) × 1e6`, in microseconds per record; `0.0` for an empty record set |

## Potential Issues

1. **`LogSpout` results do not equal real disk forced flush frequency**: The current test does not perform explicit `flush()` or `fsync()` for each record; what is measured is closer to file buffer and page cache write speed.
2. **`LifecycleSpout`'s bottleneck is primarily transaction commits**: The results largely reflect SQLite `commit()` throughput under the current disk and transaction mode, not just Python loop overhead.
3. **Start/stop costs can amplify small-sample results**: When the record count is too low, the fixed costs of thread startup, stop signal, and final `commit()` become magnified.
4. **Instability may occur with large samples**: Locally, larger samples `--log-count 500000 --lifecycle-count 50000` were attempted; `LogSpout` completed normally, but the `LifecycleSpout` phase experienced one interpreter crash, so it is recommended to treat that scale as a stress exploration value, not a stable baseline.

## Benchmark Results (Measured)

> 🟢 The timing/throughput in the tables of this section are all historical measured data and cannot be verified from source code; manual confirmation is required.
>
> The historical data were collected from a version in which records were still `dict`s; they have since been changed to frozen dataclasses, and the spout consumption hot path is basically the same,
> but if an accurate baseline is needed, it is recommended to re-run locally.

### 2026/06/17 - Windows local first measurement

> Environment: Windows, local `.venv`, model "pre-populate queue then start spout to drain", `log-count=200000`, `lifecycle-count=20000`

| Test Item | Record Count | Total Time | Throughput | Avg Time per Record |
|--------|--------|--------|------|--------------|
| `LogSpout` | 200,000 | 0.2036s | 982,287.88 records/s | 1.02 us |
| `LifecycleSpout` | 20,000 | 3.2515s | 6,151.08 records/s | 162.57 us |

**Conclusions for this round**:

- `LogSpout` is already close to one million records per second, indicating that under the current implementation the log write bottleneck is not primarily on the Python side
- `LifecycleSpout` is approximately 6.1k records per second, clearly limited by SQLite single-transaction commit
- The throughput gap between the two is approximately **160x**

### 2026/06/17 - Windows local retest (moderately enlarged samples)

> Environment: Windows, local `.venv`, same model, `log-count=300000`, `lifecycle-count=30000`

| Test Item | Record Count | Total Time | Throughput | Avg Time per Record |
|--------|--------|--------|------|--------------|
| `LogSpout` | 300,000 | 0.2960s | 1,013,446.75 records/s | 0.99 us |
| `LifecycleSpout` | 30,000 | 4.6633s | 6,433.23 records/s | 155.44 us |

**Supplementary conclusions for this round**:

- `LogSpout` remains stable at about **1 million records/s** after sample enlargement
- `LifecycleSpout` remains stable at about **6.4k records/s** after sample enlargement
- Under the current machine and implementation, `log` is not the bottleneck; `lifecycle/sqlite` is the primary limiting factor

## How to Run

```bash
python bench/bench_persist_spout.py
```

The script inserts `<project root>/src` into `sys.path` at the start, so there is no need to install the project as an importable package; you can also run it directly with the local virtual environment interpreter:

```bash
.\.venv\Scripts\python.exe bench/bench_persist_spout.py
```

## Parameter Tuning

### Adjust log sample count

```bash
python bench/bench_persist_spout.py --log-count 500000
```

### Adjust lifecycle sample count

```bash
python bench/bench_persist_spout.py --lifecycle-count 50000
```

### Adjust both sample types simultaneously

```bash
python bench/bench_persist_spout.py --log-count 300000 --lifecycle-count 30000
```

## Dependencies

- Python standard library (`argparse`, `tempfile`, `time`, `pathlib`)
- `celestialflow.persist` from project source (the package-root exports `InsertRecord`, `LifecycleSpout`, `LogRecord`, `LogSpout`) and `celestialflow.persist.util_sqlite.connect_db`