# bench/bench_persist_spout.py

> 📅 最后更新日期: 2026/11/26

## 目标

评估持久化相关 `spout` 在“队列已预填充大量记录、只测后台消费与写入”场景下的吞吐上限。

本脚本当前覆盖两类目标：

- `LogSpout`
- `LifecycleSpout`

其中：

- `LogSpout` 用于测量单线程日志写文件的清队列速度
- `LifecycleSpout` 用于测量 SQLite 生命周期记录在“每条有效变更后直接 `commit()`”模式下的事务吞吐

## 测试内容

| 测试项 | 说明 | 计时范围 |
|--------|------|----------|
| `LogSpout` | 预先构造 `LogRecord` dataclass 并压入队列，然后启动 `spout` 清空队列 | `start()` 到 `stop()` |
| `LifecycleSpout` | 预先构造 `InsertRecord` dataclass 并压入队列，然后启动 `spout` 清空队列 | `start()` 到 `stop()` |

脚本采用的模型是：

```text
preload queue -> start spout -> drain all queued records
```

因此测试结果更接近“后台写入端的极限处理速度”，不包含调用方实时生产数据的成本，也不包含
`LogObserver` / `LifecycleObserver` 的事件翻译与 `LogInlet` / `LifecycleInlet.send()` 入队成本。

```mermaid
flowchart LR
    Event["Event<br/>on_event"] --> Obs["LifecycleObserver / LogObserver"]
    Obs -->|"send(record)"| Inlet["LifecycleInlet / LogInlet<br/>仅继承 BaseInlet"]
    Inlet --> Queue["queue.Queue"]
    Queue --> Spout["LifecycleSpout / LogSpout"]

    Bench["本 benchmark<br/>直接构造 dataclass"] -.->|"绕过前三级"| Queue
```

正式运行链路由观察者消费事件、构造记录并经 Inlet 入队；本脚本则直接把记录压入
`spout.get_queue()`，只保留队列 + spout 这一段。

## 关键配置

- `--log-count`：默认 `200_000`
- `--lifecycle-count`：默认 `20_000`
- `LogSpout` 输出到临时目录下的 `bench_task_logger.log`
- `LifecycleSpout` 输出到临时目录下的 `bench_lifecycle.sqlite3`
- 两个 spout 分别由 `BenchLogSpout` / `BenchLifecycleSpout` 子类继承源码中的 `LogSpout` / `LifecycleSpout`，并覆写 `_before_start()` 把输出路径指向临时目录：`BenchLogSpout` 打开文本文件句柄，`BenchLifecycleSpout` 通过 `connect_db()` 建立 SQLite 连接
- 临时目录由 `tempfile.TemporaryDirectory()` 创建（前缀 `cf_bench_log_` / `cf_bench_lifecycle_`），退出 `with` 块即自动清理
- `LifecycleSpout` 使用当前项目实现，即“每条有效变更后直接 `commit()`”
- 记录模型已全部改为 frozen dataclass：`build_log_records()` 生成 `LogRecord(timestamp, level, message)`，`build_lifecycle_insert_records()` 以 `InsertRecord(input_event_id=..., ts=..., node=..., task=...)` 构造记录；脚本直接把 dataclass 实例压入 `spout.get_queue()`，不经过观察者或 Inlet
- `InsertRecord` 的 `parent_ids` 使用默认值 `()`；如需模拟带血缘的输入，可显式传入父事件 ID 元组

## 输出指标

`run_spout_bench()` 返回并打印四个指标：

| 指标 | 含义 |
|------|------|
| `records` | 本次写入的记录数 |
| `elapsed` | `spout.start()` → `spout.stop()` 的总耗时（秒） |
| `throughput` | `len(records) / elapsed`，单位 records/s |
| `avg per record` | `elapsed / len(records) × 1e6`，单位微秒/条；空记录集时为 `0.0` |

## 可能出现的问题

1. **`LogSpout` 结果不等于真实硬盘强制落盘频率**：当前测试没有为每条记录执行显式 `flush()` 或 `fsync()`，测到的更接近文件缓冲与页缓存写入速度。
2. **`LifecycleSpout` 的瓶颈主要在事务提交**：本轮结果很大程度上反映的是 SQLite 在当前磁盘和事务模式下的 `commit()` 吞吐，而不只是 Python 循环开销。
3. **启动和停止成本会影响小样本结果**：当记录数太少时，线程启动、终止信号和收尾 `commit()` 的固定成本会放大。
4. **大样本下可能出现不稳定现象**：本地曾尝试更大样本 `--log-count 500000 --lifecycle-count 50000`，`LogSpout` 正常完成，但 `LifecycleSpout` 阶段出现过一次解释器崩溃，因此建议把该规模视作压力探索值，而不是稳定基线。

## 基准结果（实测）

> 🟢 本节各表格中的耗时/吞吐量均为历史实测数据，无法从源码验证，需人工确认。
>
> 历史数据采集于记录仍为 `dict` 的版本；当前已改为 frozen dataclass，spout 消费热路径基本一致，
> 但如需精确基线，建议在本地重新运行。

### 2026/06/17 - Windows 本地首次实测

> 环境：Windows，本地 `.venv`，模型为“预填充队列后启动 spout 清空”，`log-count=200000`，`lifecycle-count=20000`

| 测试项 | 记录数 | 总耗时 | 吞吐 | 单条平均耗时 |
|--------|--------|--------|------|--------------|
| `LogSpout` | 200,000 | 0.2036s | 982,287.88 records/s | 1.02 us |
| `LifecycleSpout` | 20,000 | 3.2515s | 6,151.08 records/s | 162.57 us |

**本轮结论**：

- `LogSpout` 已接近百万条每秒，说明当前实现下日志写入瓶颈主要还不在 Python 侧
- `LifecycleSpout` 大约为每秒 6.1k 条，量级明显受 SQLite 单条事务提交限制
- 两者吞吐差距约为 **160x**

### 2026/06/17 - Windows 本地复测（中等放大样本）

> 环境：Windows，本地 `.venv`，模型同上，`log-count=300000`，`lifecycle-count=30000`

| 测试项 | 记录数 | 总耗时 | 吞吐 | 单条平均耗时 |
|--------|--------|--------|------|--------------|
| `LogSpout` | 300,000 | 0.2960s | 1,013,446.75 records/s | 0.99 us |
| `LifecycleSpout` | 30,000 | 4.6633s | 6,433.23 records/s | 155.44 us |

**本轮补充结论**：

- `LogSpout` 在放大样本后仍稳定在约 **100 万条/秒**
- `LifecycleSpout` 在放大样本后仍稳定在约 **6.4k 条/秒**
- 当前机器和实现下，`log` 不是瓶颈，`lifecycle/sqlite` 才是主要限制项

## 运行方式

```bash
python bench/bench_persist_spout.py
```

脚本开头会把 `<项目根>/src` 插入 `sys.path`，因此无需把项目安装为可导入包；也可以直接用本地虚拟环境解释器运行：

```bash
.\.venv\Scripts\python.exe bench/bench_persist_spout.py
```

## 参数调整

### 调整日志样本数

```bash
python bench/bench_persist_spout.py --log-count 500000
```

### 调整 lifecycle 样本数

```bash
python bench/bench_persist_spout.py --lifecycle-count 50000
```

### 同时调整两类样本

```bash
python bench/bench_persist_spout.py --log-count 300000 --lifecycle-count 30000
```

## 依赖

- Python 标准库（`argparse`、`tempfile`、`time`、`pathlib`）
- 项目源码中的 `celestialflow.persist`（包根导出的 `InsertRecord`、`LifecycleSpout`、`LogRecord`、`LogSpout`）与 `celestialflow.persist.util_sqlite.connect_db`