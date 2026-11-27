# bench/bench_http_grpc.py

> 📅 最后更新日期: 2026/11/26

## 目标

量化对比 CelestialTree 事件追踪系统在不同传输协议（不接入 / HTTP / gRPC）下的性能开销，帮助用户在高精度追踪和最低延迟之间做出权衡。

## 测试内容

| 场景 | 说明 |
|------|------|
| `bench_no_ctree` | 不调用 `chain.set_ctree()`，沿用节点默认的 `LocalEventClient`（不联网、本地生成事件 ID），作为基线 |
| `bench_http_ctree` | 通过 `CelestialTreeClient(transport="http")` 向 CelestialTree 上报事件 |
| `bench_grpc_ctree` | 通过 `CelestialTreeClient(transport="grpc")` 向 CelestialTree 上报事件 |

三个场景共用同一套图结构：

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

- **图结构**：`TaskSplitter → TaskExecutor` 的简单链
- **任务**：`no_op` 恒等函数，输入为 `{"splitter": [range(10_000)]}`
- **配置**：`TaskSplitter` 使用默认 `execution_mode="serial"`（串行展开）；`TaskExecutor` 显式设置 `execution_mode="thread"`、`max_workers=50`
- **计时**：`start_perf = time.perf_counter()` 在 `chain.run()` 之前，`end_time = time.perf_counter()` 在其之后，直接 `print(f"{场景名}: {end_time - start_perf}")`，不做多轮统计

## 关键配置

- `ctree_host`、`ctree_http_port`、`ctree_grpc_port` 通过 `load_dotenv()` 从 `.env` 读取，默认值分别为 `127.0.0.1`、`7777`、`7778`
- `bench_no_ctree` 完全不调用 `chain.set_ctree()`，因此图中各节点沿用初始化时的 `LocalEventClient`

## 可能出现的问题

1. **CelestialTree 服务未启动**：HTTP/gRPC 场景下若服务端不可用，测试会直接抛出连接异常。
2. **网络延迟主导结果**：由于任务是 `no_op`（几乎零计算），测得的时间差异几乎完全来自事件上报的网络 RTT，无法反映 CPU 密集型场景下的真实比例。
3. **HTTP 连接未复用**：当前实现每次事件上报可能新建 HTTP 连接，若使用连接池（如 `requests.Session`），HTTP 性能会显著提升。
4. **gRPC 冷启动**：gRPC 首次调用需要 TLS/握手协商，可能在短任务中表现为较高延迟。

## 基准结果（实测）

> 🟢 本节表格中的耗时均为历史实测数据，无法从源码验证，需人工确认。

### 历史结果 - 本地 CelestialTree（时间未记录）

> 环境：Windows，Python 3.10，TaskSplitter → TaskExecutor 链，处理 `range(1e4)`
> 外部服务：本地 CelestialTree（HTTP + gRPC）

| 场景 | 耗时 | overhead vs 基线 |
|------|------|------------------|
| **no ctree**（基线） | 4.14s | — |
| **http ctree** | 9.46s | +129% |
| **grpc ctree** | 9.25s | +124% |

**关键结论**：
- HTTP 与 gRPC 在该场景下性能几乎持平（差距 < 2%）
- 事件追踪引入约 **2.3x** 的总耗时增长（4.14s → 9.3s）
- 由于任务是 `no_op`（零计算），overhead 比例被放大；在 CPU 密集型任务中，此比例会显著降低
- gRPC 并未表现出明显优势，可能是因为本地网络 RTT 极低，HTTP 连接复用后差距缩小

### 2026/06/16 - 本轮未重跑（外部服务不可用）

> 说明：检查 `127.0.0.1:7777` 与 `127.0.0.1:7778` 时，CelestialTree 的 HTTP / gRPC 端口均不可用

- `bench_http_grpc.py` 依赖本地 CelestialTree 服务，因此本轮未写入新的耗时数据
- 历史结果仍可用于参考协议开销量级，但若要得到当前版本的可比数据，需要先启动对应的 HTTP 与 gRPC 服务端

## 运行方式

```bash
python bench/bench_http_grpc.py
```

## 参数调整

### 只测试特定传输模式

在 `main()` 中可注释掉不需要的模式：

```python
def main():
    bench_no_ctree()       # 仅测试基线
    # bench_http_ctree()   # 跳过 HTTP
    # bench_grpc_ctree()   # 跳过 gRPC
```

### 调整任务规模

由 `TaskSplitter` 展开 `range(10_000)`，可修改为更大或更小：

```python
# 快速验证（少量任务）
range(100)

# 高负载测试
range(100_000)
```

### 调整并发 Worker 数

```python
# 在函数内部修改
max_workers=20   # 减少并发
# max_workers=100  # 增加并发
```

修改后运行：

```bash
python bench/bench_http_grpc.py
```

## 依赖

- `celestialflow`（`TaskChain`、`TaskSplitter`、`TaskExecutor`）
- `celestialtree`（需额外安装；源码仓库中可通过 `uv sync --group dev` 获取）
- `python-dotenv`
- 外部服务：CelestialTree（HTTP 端口 + gRPC 端口）
