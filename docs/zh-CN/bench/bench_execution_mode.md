# bench/bench_execution_mode.py

> 📅 最后更新日期: 2026/11/26

## 目标

对比 `TaskExecutor` 在三种执行模式（`serial`、`thread`、`async`）下处理 CPU 密集型任务（斐波那契）和 I/O 密集型任务（sleep）的性能差异。使用框架内置的 `benchmark_executor` 工具统一输出对比报告。

## 测试内容

### `bench_executor_fibonacci`
- **任务**：计算斐波那契数列，输入为 `list(range(25, 32)) + [0, 27, None, 0, ""]`（共 12 个任务，含 4 个异常边界）
- **配置**：`max_workers=6`，`max_retries=1`，重试 `ValueError`
- **对比模式**：`serial`、`thread`、`async`

两种斐波那契实现**使用相同的迭代算法 O(n)**，确保公平对比：

```python
# 同步版 — 迭代，O(n)
def fibonacci(n):
    ...
    prev, curr = 1, 1
    for _ in range(3, n + 1):
        prev, curr = curr, prev + curr
    return curr

# 异步版 — 迭代 + 每 8 轮协程出让，O(n)
async def fibonacci_async(n):
    ...
    prev, curr = 1, 1
    for i in range(3, n + 1):
        prev, curr = curr, prev + curr
        if i % 8 == 0:
            await asyncio.sleep(0)  # 让出事件循环
    return curr
```

唯一差异是 `fibonacci_async` 每 8 次迭代有一处 `await` 出让点，这是 async 执行模式本身固有的协作式调度特性。

### `bench_executor_sleep`
- **任务**：纯睡眠 1 秒（模拟 I/O 等待），同步和异步版行为完全一致
- **配置**：`max_workers=6`，`max_retries=0`
- **对比模式**：`serial`、`thread`、`async`

## 关键参数

| 参数 | 值 | 说明 |
|------|-----|------|
| `max_workers` | 6 (CPU) / 6 (I/O) | 并发 worker 数 |
| `max_retries` | 1 (CPU) / 0 (I/O) | 重试次数 |

## 可能出现的问题

1. **CPU 密集任务受 GIL 限制**：Python 的 GIL 限制了同一时刻只有一个线程执行 Python 字节码。`thread` 模式下即便开了 6 个 worker，纯计算的大部分时间仍被 GIL 串行化。
2. **`asyncio` 事件循环冲突**：`main()` 使用 `asyncio.run()`，在 Jupyter 或已有事件循环的环境中运行会报错。
3. **`benchmark_executor` 输出格式**：该工具调用 `clone_node()` 复制模板执行器，对副本依次 `set_execution_mode(mode)` 后重复运行同一批任务，最后打印 `Use time:<表格>`；总耗时 ≈ 模式数 × 单轮耗时，而单轮耗时由 `max_workers` 并发度与单任务耗时共同决定（`serial` 近似为任务数 × 单任务耗时，`thread`/`async` 则在并发上限内重叠执行）。`async` 模式使用传入的 `executor_async` 模板，其余模式使用同步模板。

## 运行方式

```bash
python bench/bench_execution_mode.py
```

## 参数调整

### 单独运行某个测试场景

在 `bench/bench_execution_mode.py` 的 `main()` 中可选择性运行：

```python
async def main():
    await bench_executor_fibonacci()
    await bench_executor_sleep()
```

```bash
# 修改后运行
python bench/bench_execution_mode.py
```



### 自定义输入范围

斐波那契测试的输入在函数内部的 `bench_task_1` 列表中定义，可修改任务列表：

```python
# 仅测试小数值（快速验证）
bench_task_1: list[Any] = [10, 15, 20]

# 扩大范围
bench_task_1: list[Any] = list(range(20, 35))
```

## 基准结果（实测）

> 🟢 本节各表格中的耗时均为历史实测数据，无法从源码验证，需人工确认。

### 历史结果 - Windows 执行模式对比（时间未记录）

> 环境：Windows，Python 3.10

#### 场景一：斐波那契（CPU 密集型）
输入 12 个任务（含 4 个异常边界：两个 `0` 与 `None`、`""` 均会触发异常），max_workers=6，max_retries=1。三种模式使用**相同的迭代 O(n) 算法**。

| 模式 | 耗时 | 说明 |
|------|------|------|
| serial | 0.0065s | 单线程顺序执行，纯计算无调度开销 |
| thread | 0.0048s | 6 线程并发，受 GIL 限制，提升有限 |
| async | 0.0062s | 协程并发，迭代中的 await 出让点允许并发，但仍受限于纯计算本质 |

> 🟢 三种模式耗时在同一量级（~5-6ms）。thread 略快是因为 GIL 在高频迭代的出让点之间仍有少量并发窗口；async 的 `await` 出让点带来了极微量的协程调度开销。整体差异在微秒级，CPU 密集任务三者均无明显加速。

#### 场景二：sleep_1（I/O 密集型）
输入 6 个任务，每个睡眠 1 秒，max_workers=6。同步和异步版 sleep 行为一致，对比结果可直接反映执行模式差异。

| 模式 | 耗时 | 说明 |
|------|------|------|
| serial | 6.010s | 顺序睡眠，总耗时 ≈ 6 × 1s |
| thread | 1.006s | 6 线程并行，总耗时 ≈ 1s + 调度开销 |
| async | 1.009s | 协程并行，与 thread 基本持平 |

**关键结论**：
- **I/O 密集型任务**：thread 和 async 均能实现近乎理论最优的并行度（~6x 加速），两者差距可忽略
- **CPU 密集型任务**：三者耗时在同一量级。纯计算任务受 Python GIL 限制，thread 无显著优势；async 在协程出让点可并发但整体提升有限
- 选择执行模式的核心依据是**任务本质**：I/O 等待用 thread/async，纯计算考虑 GIL 影响（或考虑多进程）

### 2026/06/16 - 本地复测

> 环境：Windows，当前代码版本直接运行 `bench/bench_execution_mode.py`

#### 场景一：斐波那契（CPU 密集型）

| 模式 | 耗时 |
|------|------|
| serial | 0.2191s |
| thread | **0.1432s** |
| async | 0.1456s |

#### 场景二：sleep_1（I/O 密集型）

| 模式 | 耗时 |
|------|------|
| serial | 6.1359s |
| thread | **1.1359s** |
| async | 1.1485s |

**本轮补充结论**：
- CPU 场景下 `thread` 与 `async` 明显快于 `serial`，但两者差距很小，说明当前任务规模下调度与计算混合占主导
- I/O 场景下 `thread` 与 `async` 依旧接近理论并行上限，均比串行快约 **5.3x**
- 这轮复测和历史结论一致：执行模式选择首先取决于任务是否存在可并行等待时间

### 2026/08/18 - 本地复测

> 环境：macOS，Python 3.14.3，当前代码版本直接运行 `bench/bench_execution_mode.py`

#### 场景一：斐波那契（CPU 密集型）

| 模式 | 耗时 |
|------|------|
| serial | 0.0004185s |
| thread | 0.0005510s |
| async | 0.0007913s |

#### 场景二：sleep_1（I/O 密集型）

| 模式 | 耗时 |
|------|------|
| serial | 6.0200s |
| thread | 1.0064s |
| async | 1.0025s |

**本轮补充结论**：
- CPU 场景下，当前输入规模非常小，`serial` 反而是最快的；`thread` 与 `async` 的额外调度开销已经超过了并发收益
- I/O 场景下，`thread` 与 `async` 依旧接近理论并行上限，均把总耗时压到约 1 秒，其中 `async` 略快但差距可以忽略
- 这轮结果比 2026/06/16 的 CPU 数据低很多，主要是因为运行环境从 Windows 切换到了 macOS（CPU 单核性能、Python 实现细节等差异）；两轮 CPU benchmark 不应直接比较绝对值

### 2026/09/23 - 本地复测（Windows / Python 3.14.3）

> 环境：Windows，Python 3.14.3，命令 `uv run .\bench\bench_execution_mode.py`

#### 场景一：斐波那契（CPU 密集型）

| 模式 | 耗时 | 相对 serial |
|------|------|------|
| serial | 0.0430s | 1.00x |
| thread | 0.0149s | **2.89x** |
| async | 0.0131s | **3.28x** |

#### 场景二：sleep_1（I/O 密集型）

| 模式 | 耗时 | 相对 serial |
|------|------|------|
| serial | 6.0180s | 1.00x |
| thread | **1.0126s** | 5.94x |
| async | 1.0194s | 5.90x |

**本轮补充结论**：
- **CPU 场景**：`thread` 和 `async` 分别比 `serial` 快约 2.9x 和 3.3x。这里加速来源并非 CPU 并行，而是**单任务框架开销**：`bench_task_1` 中最大的 `n` 也只有 31，迭代算法仅需约 30 次循环，纯计算耗时在微秒级，因此测得时间主要由每个任务的 metrics、日志/生命周期写入（funnel inlet）以及 4 个异常任务的重试处理构成。这些开销偏向 I/O 性质，`thread`/`async` 可跨 worker 重叠执行，而 `serial` 只能顺序承担。
- 另外，`serial` 是 `benchmark_executor` 中第一个运行的模式，可能额外承担了一次性的全局 spout/lifecycle 初始化开销，这会进一步放大它与后续两种模式的差距。因此本轮 CPU 数据**不能**读作“多线程加速了 CPU 计算”。
- **I/O 场景**：`thread` 与 `async` 都接近理论最优的 6x（分别 5.94x / 5.90x），与 6 个 `max_workers` 的并行上限基本吻合。
- 本轮 `thread` 略快于 `async`（约 0.7%），与 2026/08/18 的 macOS 复测（`async` 略快）相反，属于**噪声级差异**，两者在该场景下可视为等价。
- 与 2026/08/18 的 macOS 数据对比时要注意：环境从 macOS 切回 Windows，且 CPU 场景的绝对值受框架启动开销影响很大，两轮结果不应直接比较。

## 依赖

- `celestialflow`（`TaskExecutor`、`benchmark_executor`）
- 脚本中 `# executor.add_observer(TaskProgress())` 等行均为注释状态，当前不启用任何观察者；`TaskProgress` 已不在当前源码中，这些注释仅作历史残留，不应取消注释
