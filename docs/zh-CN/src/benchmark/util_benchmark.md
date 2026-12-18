# src/celestialflow/benchmark/util_benchmark.py

> 📅 最后更新日期: 2026/12/18

`benchmark/util_benchmark.py` 提供执行器与任务图的性能基准测试，用于对比不同执行模式 / 图模式的耗时差异。

> ⚠️ 本文件是 benchmark 内部实现；`benchmark_executor` 与 `benchmark_graph` 通过 `celestialflow/__init__.py` 集中导出后才是受支持的公共 API。

## 设计目的

- 对比 `serial` / `thread` / `async` 执行模式的耗时；
- 对比 `serial` / `thread` / `async` 图模式与各执行模式的组合；
- 验证并行化效果并发现性能瓶颈。

## 主要函数

### benchmark_executor

```python
type AnyTaskExecutor = TaskExecutor[Any, Any]

async def benchmark_executor(
    sync_executor: AnyTaskExecutor,
    async_executor: AnyTaskExecutor,
    task_source: Iterable[Any],
    execution_modes: list[str] | None = None,
) -> dict[str, Any]:
    """
    对执行器进行基准测试。

    :param sync_executor: 同步执行器模板（用于 serial/thread execution_mode）
    :param async_executor: 异步执行器模板（用于 async execution_mode）
    :param task_source: 任务源，用于生成任务列表
    :param execution_modes: 执行模式列表，默认 ["serial", "thread", "async"]
    :return: 测试结果字典（含 use_time, execution_modes, table）
    """
```

测试流程：

1. `task_source` 先整体物化为 `task_list`（`list(task_source)`），后续所有模式跑同一批任务；
2. 逐个遍历 `execution_modes`；
3. `async` 模式克隆 `async_executor`，其余模式克隆 `sync_executor`：
   - 通过 [`util_clone.clone_node()`](./util_clone.md) 创建全新节点，避免上一次运行的状态污染；
4. 调用 `set_execution_mode(mode)` 设置当前测试模式；
5. 用 `time.perf_counter()` 取起点 `start_perf`：
   - `serial` / `thread`：`cloned_executor.run(task_list)`；
   - `async`：`await cloned_executor.run_async(task_list)`；
6. 把 `time.perf_counter() - start_perf` 记为该模式耗时；
7. 通过 `format_table(use_time, execution_modes, ["Time"])` 输出时间表格并 `print`，返回结果字典。

> 计时窗口包裹的是 `run()` / `run_async()` 整体调用，因此**包含运行期资源（lifecycle / log spout、观察者）的装配与收尾**，不是纯任务执行耗时。

输出示例（`format_table` 生成的带边框表格，数值单位为秒；行名列为 `#`，数据列为 `Time`）：

```text
+--------+--------+
| #      | Time   |
+--------+--------+
| serial | 2.3401 |
| thread | 0.8932 |
| async  | 0.6714 |
+--------+--------+
```

### benchmark_graph

```python
async def benchmark_graph(
    sync_graph: TaskGraph,
    async_graph: TaskGraph,
    init_tasks_dict: Mapping[str, Iterable[Any]],
    graph_modes: list[str] | None = None,
    execution_modes: list[str] | None = None,
) -> dict[str, Any]:
    """
    对任务图进行基准测试，覆盖 ``graph_mode × execution_mode`` 的全部组合。

    - ``sync_graph`` 用于 ``execution_mode in {"serial", "thread"}`` 的单元格；
    - ``async_graph`` 用于 ``execution_mode == "async"`` 的单元格；
    - ``graph_mode`` 决定当前单元格使用 ``run()`` 还是 ``run_async()`` 启动。

    :param sync_graph: 同步任务图模板（用于 serial/thread execution_mode）
    :param async_graph: 异步任务图模板（用于 async execution_mode）
    :param init_tasks_dict: 初始任务字典，键为任务标签，值为任务列表
    :param graph_modes: 图执行模式列表，默认 ["serial", "thread", "async"]
    :param execution_modes: 执行模式列表，默认 ["serial", "thread", "async"]
    :return: 测试结果字典（含 use_time, table, graph_modes, execution_modes）
    """
```

测试流程：

1. `init_tasks_dict` 先整体浅拷贝为 `base_tasks`（每个节点的任务再物化成 `list`），保证每个单元格都从原始任务集出发；
2. 遍历 `graph_modes` × `execution_modes` 的全部组合；
3. 克隆任务图：`execution_mode == "async"` 时克隆 `async_graph`，否则克隆 `sync_graph`；
   - `clone_graph()` 支持 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 混合组成的图；含其他节点类型时抛 `ConfigurationError`；
4. 调用 `set_graph_mode(graph_mode)` 与 `set_node_execution_mode(execution_mode)`，并为当前单元格重新复制一份任务字典；
5. 用 `time.perf_counter()` 取起点 `start_perf`：
   - `graph_mode == "async"`：`await cloned_graph.run_async(run_tasks)`；
   - 否则执行 `cloned_graph.run(run_tasks)`；其中 `execution_mode == "async"` 的组合通过 `asyncio.to_thread()` 启动，避免与 `benchmark_graph()` 自身的事件循环冲突；
6. 记录 `time.perf_counter() - start_perf`，通过 `format_table(test_table_list, graph_modes, execution_modes, "graph/execution")` 输出时间表格，行名列为 `graph/execution`。

> 计时窗口同样包裹整体 `run()` / `run_async()` 调用，包含运行期资源装配与收尾。

输出示例（数值单位为秒）：

```text
+-----------------+--------+--------+--------+
| graph/execution | serial | thread | async  |
+-----------------+--------+--------+--------+
| serial          | 5.2341 | 3.4512 | 3.2123 |
| thread          | 2.1234 | 1.8912 | 1.6543 |
| async           | 2.0534 | 1.7345 | 1.4234 |
+-----------------+--------+--------+--------+
```

## 使用示例

### 测试执行器

```python
import asyncio

from celestialflow import TaskExecutor
from celestialflow.benchmark.util_benchmark import benchmark_executor


def sync_task(x):
    return x * 2


async def async_task(x):
    await asyncio.sleep(0.01)
    return x * 2


sync_executor = TaskExecutor("SyncBench", sync_task)
async_executor = TaskExecutor("AsyncBench", async_task)

asyncio.run(
    benchmark_executor(
        sync_executor=sync_executor,
        async_executor=async_executor,
        task_source=range(1000),
        execution_modes=["serial", "thread", "async"],
    )
)
```

### 测试任务图

```python
import asyncio

from celestialflow import TaskExecutor, TaskGraph
from celestialflow.benchmark.util_benchmark import benchmark_graph


def process_a(x: int) -> int:
    return x * 2


def process_b(x: int) -> int:
    return x + 1


async def async_process_a(x: int) -> int:
    return x * 2


async def async_process_b(x: int) -> int:
    return x + 1


stage_a = TaskExecutor("A", process_a)
stage_b = TaskExecutor("B", process_b)
async_stage_a = TaskExecutor("A", async_process_a)
async_stage_b = TaskExecutor("B", async_process_b)

sync_graph = TaskGraph(name="SyncGraph")
sync_graph.set_nodes([stage_a, stage_b])
sync_graph.connect([stage_a], [stage_b])

async_graph = TaskGraph(name="AsyncGraph")
async_graph.set_nodes([async_stage_a, async_stage_b])
async_graph.connect([async_stage_a], [async_stage_b])

asyncio.run(
    benchmark_graph(
        sync_graph=sync_graph,
        async_graph=async_graph,
        init_tasks_dict={stage_a.get_name(): range(100)},
    )
)
```

## 测试矩阵

### 执行器测试维度

| 维度 | 说明 |
|------|------|
| `serial` | 单线程串行执行 |
| `thread` | 线程池并发执行 |
| `async` | 协程异步执行 |

### 任务图测试维度

**Graph Mode（图模式）**：

- `serial`：节点在主线程运行；
- `thread`：节点在独立线程运行；
- `async`：图在事件循环中统一调度；同步节点转入线程执行，异步节点直接协程执行。

**Execution Mode（执行模式）**：

- `serial`：节点内部串行执行；
- `thread`：节点内部线程池执行；
- `async`：节点内部协程异步执行。

组合示例：

| Graph \ Execution | serial | thread | async |
|-------------------|--------|--------|-------|
| serial | S-S | S-T | S-A |
| thread | T-S | T-T | T-A |
| async  | A-S | A-T | A-A |

## 返回值

`benchmark_executor` 返回：

- `use_time`：`list[list[float]]`，每个 `execution_mode` 一行、每行只有一个元素（对应表格唯一的 `Time` 列），行顺序与 `execution_modes` 一致；
- `execution_modes`：测试的执行模式列表（对应表格的行名）；
- `table`：格式化后的时间表格字符串（列名为 `["Time"]`，行号列标题为默认的 `#`）。

`benchmark_graph` 返回：

- `use_time`：`list[list[float]]`，`graph_modes × execution_modes` 的耗时矩阵（行、列与表格对应）；
- `table`：格式化后的时间表格字符串（行名列为 `graph/execution`）；
- `graph_modes`：测试的图模式列表（对应表格的行）；
- `execution_modes`：测试的执行模式列表（对应表格的列）。

## 注意事项

1. **克隆机制**：每次测试都通过 `clone_node()` / `clone_graph()` 克隆模板，避免状态污染。
2. **任务固定**：`benchmark_executor` 先物化任务源，`benchmark_graph` 为每个单元格重新复制任务列表，保证各模式跑同一批任务。
3. **资源竞争**：线程模式可能因资源竞争影响结果，建议多次测试。
4. **异步要求**：两个函数都是异步函数，需要 `await` 或 `asyncio.run()`。
5. **模板分离**：需要分别提供同步 / 异步模板，因为 `execution_mode="async"` 需要 async 函数。
6. **矩阵完整性**：`benchmark_graph` 默认覆盖 `serial/thread/async × serial/thread/async` 的 9 种组合。
7. **节点类型限制**：`clone_graph` 支持 `TaskExecutor` / `TaskSplitter` / `TaskRouter` 及其混合图；含其他节点类型时抛 `ConfigurationError`。
8. **非法模式**：`execution_modes` / `graph_modes` 中传入 `serial` / `thread` / `async` 以外的字符串时，会在 `set_execution_mode()` / `set_graph_mode()` 处抛出 `InvalidOptionError`。
9. **计时口径**：两个函数都使用 `time.perf_counter()`，计时窗口包含 `run()` / `run_async()` 的运行期资源装配与收尾，因此数值偏大且不等于纯任务执行时间。
10. **克隆保留的配置**：`clone_node` 复制 `name` / `func` / `execution_mode` / `max_workers` / `max_retries` / `max_queue_size` / `max_info` / `skip_func` / `delay_func` 与 `retry_exceptions`；已注册的观察者与运行期状态不会复制。
11. **内部工具**：`util_benchmark.py` 本体属于 benchmark 内部模块，外部代码请通过 `from celestialflow import benchmark_executor, benchmark_graph` 访问。
