# tests/benchmark/test_benchmark.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证 `celestialflow.benchmark.util_benchmark` 中的 `benchmark_graph` 与 `benchmark_executor` 基准函数，确保它们能在 `serial` / `thread` / `async` 三种模式下输出完整的执行时间矩阵。

## 核心测试对象

- `benchmark_graph`: 接受同步与异步两个 `TaskGraph` 实例，对两者进行 `graph_mode × execution_mode` 的 3×3 组合基准测试。
- `benchmark_executor`: 接受同步与异步两个 `TaskExecutor` 实例，对 `execution_mode` 的三种取值进行基准测试。
- `TaskGraph`: 通过 `set_nodes([TaskExecutor(...)])` 构造最小可运行图，节点类型为 `TaskExecutor`。
- `TaskExecutor`: 构造最小可运行的同步/异步执行器。

## 测试覆盖矩阵

| 测试类 | 用例 | 覆盖目标 |
|--------|------|----------|
| `TestBenchmarkGraph` | `test_benchmark_graph_covers_all_nine_combinations` | `benchmark_graph` 返回 3×3 的 graph/execution 组合矩阵 |
| `TestBenchmarkExecutor` | `test_benchmark_executor_returns_execution_modes` | `benchmark_executor` 返回统一的 `execution_modes` 列顺序 |

## 关键测试场景

### `test_benchmark_graph_covers_all_nine_combinations`

- 构造同步图 `sync_graph`（`TaskGraph("sync_graph")` + `set_nodes([TaskExecutor("s", add_one, execution_mode="serial")])`）。
- 构造异步图 `async_graph`（`TaskGraph("async_graph", graph_mode="async")` + `set_nodes([TaskExecutor("s", async_add_one, execution_mode="async")])`）。
- 以 `{"s": [1, 2, 3]}` 作为初始任务调用 `await benchmark_graph(sync_graph, async_graph, {"s": [1, 2, 3]})`。
- 断言：
  - 返回字典的 `graph_modes` 等于 `["serial", "thread", "async"]`。
  - `execution_modes` 等于 `["serial", "thread", "async"]`。
  - `use_time` 是 3 行 3 列的二维列表。

### `test_benchmark_executor_returns_execution_modes`

- 构造同步执行器 `sync_executor`（`execution_mode="serial"`，同步函数 `add_one`）与异步执行器 `async_executor`（`execution_mode="async"`，异步函数 `async_add_one`）。
- 以 `[1, 2, 3]` 作为任务列表调用 `await benchmark_executor(sync_executor, async_executor, [1, 2, 3])`。
- 断言：
  - 返回字典的 `execution_modes` 等于 `["serial", "thread", "async"]`。
  - `use_time` 是 3 行 1 列的二维列表（每个 execution_mode 一条结果）。

```mermaid
flowchart LR
    A[构造 sync/async 图<br/>TaskGraph.set_nodes] --> B[benchmark_graph]
    B --> C["graph_modes × execution_modes<br/>3×3 use_time 矩阵"]

    D[构造 sync/async 执行器] --> E[benchmark_executor]
    E --> F["execution_modes<br/>3×1 use_time 矩阵"]
```

## 运行方式

```bash
# 全部执行
pytest tests/benchmark/test_benchmark.py -v

# 仅运行图基准测试
pytest tests/benchmark/test_benchmark.py -k "graph" -v

# 仅运行执行器基准测试
pytest tests/benchmark/test_benchmark.py -k "executor" -v
```

## 重要细节

- `benchmark_graph` 内部会按 `graph_mode` × `execution_mode` 的笛卡尔积展开为 9 个独立执行组合，并使用 `clone_graph` 复制图结构以避免相互干扰。`clone_graph` 支持由 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 组成的图，遇到其它节点类型会抛 `ConfigurationError`。
- `benchmark_executor` 仅在 `execution_mode` 维度上做笛卡尔积（3 种执行模式），并使用 `clone_node` 复制执行器（克隆体不共享原执行器的观察者、队列与事件客户端）。
- 两个测试均通过 `pytest.mark.asyncio` 装饰为异步协程，由 `await` 触发基准循环并等待完成。

## 注意事项

- 基准测试需要 `celestialflow.benchmark` 依赖，克隆与基准工具的真实实现分别位于 `src/celestialflow/benchmark/util_clone.py` 与 `src/celestialflow/benchmark/util_benchmark.py`。
- 本文件中的测试仅校验返回矩阵的结构完整性，不对具体耗时数值做断言。
