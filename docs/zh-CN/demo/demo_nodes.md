# demo/demo_nodes.py

> 📅 最后更新日期: 2026/11/26

## 目标

演示 CelestialFlow 中结构型特殊节点的使用：`TaskSplitter`（任务拆分）和 `TaskRouter`（任务路由），以及多个 `TaskExecutor` 节点之间的协作。展示循环依赖、批量拆分和条件分发等图结构能力。

## 演示场景

### `demo_splitter_0`
模拟爬虫工作流：

```mermaid
flowchart TD
    GenURLs["GenURLs<br/>生成 URL 列表"] -->|直接输出| Logger["Logger<br/>记录爬取信息"]
    GenURLs -->|直接输出| Splitter["Splitter<br/>将 URL 列表拆分为单条"]
    Splitter -->|单个 URL| Downloader["Downloader<br/>下载资源"]
    Splitter -->|单个 URL| Parser["Parser<br/>解析新 URL"]
    Parser -.->|回环| GenURLs
```

- `GenURLs` → 生成 URL 列表
- `Logger` → 记录爬取信息
- `Splitter` → 将 URL 列表拆分为单个 URL
- `Downloader` → 下载资源
- `Parser` → 解析新 URL 并回环到 `GenURLs`

**图结构**：含环图（`Parser → GenURLs`）

### `demo_splitter_1`
演示大数据包拆分：输入 `[range(5_000)]` 被包装在单个任务中传入 `TaskSplitter("Splitter", no_op)`，下游 `Process` 逐个接收处理，避免一次性加载过多任务到内存。该场景当前未被 `__main__` 调用。

> 规模取 `5_000` 而非更大值，是因为每个任务都会写入 lifecycle 记录（SQLite 单条提交约 6k 条/秒），而 spout 收尾等待上限为 5 秒。

### `demo_router_0`
演示 `TaskRouter` 根据奇偶性将任务分发到不同下游节点。

```mermaid
flowchart LR
    Origin["Origin<br/>sleep_1"] -->|"n"| Router["Router<br/>router=router_even"]
    Router -->|偶数 n % 2 == 0| StageA["StageA<br/>thread | 2 workers"]
    Router -->|奇数 n % 2 != 0| StageB["StageB<br/>thread | 2 workers"]
```

路由逻辑：`Origin` 阶段只原样产出输入整数，`TaskRouter` 持有 `router_even(n) -> dict[str, int]`，由其 `func` 根据奇偶性返回目标名到任务的映射，框架据此把原始任务分发到 `StageA`（偶数）或 `StageB`（奇数）。

## 关键配置

- `demo_splitter_0`：`TaskExecutor`（`GenURLs` / `Logger` / `Downloader` / `Parser`）均设 `max_workers=4`，`TaskSplitter("Splitter", no_op)` 的拆分函数为 `no_op`；随后通过 `graph.set_graph_mode("thread")` 与 `graph.set_node_execution_mode("thread")` 统一设为 `"thread"` 模式
- `demo_splitter_1`：`TaskSplitter("Splitter", no_op)` 负责拆分，`Process` 使用 `execution_mode="thread"`、`max_workers=50`，整体由 `TaskChain` 串联
- `demo_router_0`：`Origin` / `StageA` / `StageB` 均使用 `execution_mode="thread"`（`max_workers=4` / `2` / `2`），`Router` 为 `TaskRouter` 节点
- 源码没有调用 `set_ctree()`，事件默认走 `LocalEventClient`

## 可能出现的问题

1. **长耗时**：`demo_splitter_0` 中各阶段含 4-6 秒随机 sleep，完整执行可能超过 1 分钟。
2. **含回环，可能不自动结束**：`demo_splitter_0` 存在 `Parser → GenURLs` 回环，且 `graph.run(..., if_put_signal=False)` 不注入自动终止信号；部分 URL 会不断产生新任务继续循环，建议按 **Ctrl+C** 手动终止。
3. **无断言**：演示脚本，不验证结果正确性。
4. **`demo_splitter_1` 规模受限**：`range(5_000)` 会被拆成 5000 个下游任务，每个任务都写 lifecycle 记录，耗时与磁盘 I/O 相关。

## 运行方式

```bash
# 运行默认演示（demo_splitter_0）
python demo/demo_nodes.py

# 修改 __main__ 后可运行其他场景
# 如将 demo_splitter_0() 替换为 demo_router_0()
```

> **注意**：当前 `__main__` 仅调用 `demo_splitter_0()`；`demo_splitter_1()` 未被调用，`demo_router_0()` 在源码中被注释，需要手动在 `__main__` 中执行或取消注释才能运行。

## 预期行为

源码没有为任何节点注册 `PrintObserver`，也没有 `print` 语句，因此终端只会出现框架自身的运行日志，**不会打印逐任务明细**。

### `demo_splitter_0`（爬虫工作流）

`GenURLs` 生成 URL 元组后同时送给 `Logger` 与 `Splitter`；`Splitter` 用 `no_op` 把元组拆成单个 URL，分别交给 `Downloader` 与 `Parser`；`Parser` 的结果回环到 `GenURLs`。由于含环且不注入终止信号，进程通常不会自行结束，需要 **Ctrl+C**。各 `*_sleep` 函数随机等待 4~6 秒，完整运行可能超过 1 分钟。

### `demo_router_0`（奇偶路由）

`Origin` 用 `sleep_1` 原样返回 `range(20)` 的整数；`Router` 调用 `router_even`，偶数任务进入 `StageA`，奇数任务进入 `StageB`。该图为 DAG，`graph.run(...)` 使用默认 `if_put_signal=True`，处理完 20 个任务后自动结束。

### `demo_splitter_1`（大数据拆分）

`[range(5_000)]` 作为单个任务进入 `Splitter`，被拆成 5000 个整数交给 `Process`（`no_op`）处理；同样没有任务级打印。

## 依赖

- `celestialflow`（`TaskGraph`、`TaskExecutor`、`TaskChain`、`TaskSplitter`、`TaskRouter`）
- `demo_utils`
