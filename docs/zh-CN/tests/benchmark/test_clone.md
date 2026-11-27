# tests/benchmark/test_clone.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证 `celestialflow.benchmark.util_clone` 中的 `clone_node` 与 `clone_graph`，确保克隆后的节点 / 任务图在属性、结构与事件客户端上既与原对象等价，又与原对象相互独立。测试覆盖三类框架内置节点（`TaskExecutor` / `TaskSplitter` / `TaskRouter`），以及非连通节点、无源环图和混合内置节点类型等图结构。

## 核心测试对象

- `clone_node`：克隆单个内置任务节点，返回同类型的新实例。
  - 保留 `name`、`func`（同一函数对象）、`execution_mode`、`max_workers`、`max_retries`、`max_queue_size`、`max_info`、`skip_func`。
  - 通过 `set_retry_exceptions(*node.retry_exceptions)` 复制重试异常元组。
  - 克隆体不复用原节点的观察者、队列与事件客户端。
- `clone_graph`：克隆整个 `TaskGraph`。
  - 遍历 `graph.get_nodes()`（即图中已注册的全部节点）逐个调用 `clone_node`，因此非连通分量也能被完整复制。
  - 保留图名、`graph_mode` 与全部边。
  - 通过 `clone_event_client(graph.ctree_client)` 生成事件客户端；默认 `LocalEventClient` 会新建实例（测试断言克隆前后是两个对象），其它 `EventClient` 实现当前直接复用同一实例。
  - 仅支持 `TaskExecutor` / `TaskSplitter` / `TaskRouter`，遇到其它节点类型抛 `ConfigurationError`。
- `LocalEventClient`：未显式设置事件客户端时 `TaskGraph` 使用的默认本地客户端，用于验证克隆图的事件总线独立性。

## 关键测试场景

### `clone_node` 对三种内置节点

- **`TaskExecutor`**：克隆后 `name` / `func` / `execution_mode` 一致；克隆体是不同对象；修改克隆体的 `execution_mode` 不影响原对象。
- **`TaskSplitter`**：克隆后仍是 `TaskSplitter`，保留核心属性与 `retry_exceptions`。
- **`TaskRouter`**：克隆后仍是 `TaskRouter`，保留核心属性与 `retry_exceptions`。

### `clone_node` 作为图节点

复用同一组断言（属性一致、对象独立、修改互不影响），确认 `clone_node` 在图节点上下文中语义不变。

### `clone_graph` 结构与独立性

- 简单 DAG（`A → B → C`）：克隆后源节点、`OrderGraph` 节点集合、出边邻接表均一致。
- 修改克隆图中节点 `A` 的 `execution_mode` 不影响原图节点 `A`。
- 默认 `LocalEventClient` 在克隆后保持实例独立。

### `clone_graph` 边界结构

- **非连通节点**：`A → B` 且 `C` 孤立时，克隆图仍包含 `A`、`B`、`C`，且 `C` 的出边为空列表。
- **无源环图**：`graph_mode="thread"` 的 `A ↔ B` 环没有源节点，克隆图仍保留 `graph_mode`、节点集合与双向边。
- **混合内置节点**：`TaskSplitter → TaskRouter → [TaskExecutor, TaskExecutor]` 克隆后，各节点类型与边关系保持不变。

## 测试覆盖矩阵

| 测试函数 | 覆盖目标 |
|----------|----------|
| `test_clone_node_executor_same_attributes` | `TaskExecutor` 克隆后关键属性一致 |
| `test_clone_node_executor_different_object` | 克隆返回新对象 |
| `test_clone_node_executor_independent` | 修改克隆不影响原执行器 |
| `test_clone_node_splitter_same_attributes` | `TaskSplitter` 类型、属性与重试配置一致 |
| `test_clone_node_router_same_attributes` | `TaskRouter` 类型、属性与重试配置一致 |
| `test_clone_graph_node_same_attributes` | 作为图节点时克隆保留核心属性 |
| `test_clone_graph_node_different_object` | 作为图节点时返回独立对象 |
| `test_clone_graph_node_independent` | 作为图节点时修改克隆不影响原节点 |
| `test_clone_graph_structure` | DAG 结构、源节点、`OrderGraph` 节点与边一致 |
| `test_clone_graph_independent` | 克隆图节点修改不影响原图 |
| `test_clone_graph_creates_independent_local_event_client` | 本地事件客户端实例独立 |
| `test_clone_graph_keeps_disconnected_nodes` | 非连通节点也被完整克隆 |
| `test_clone_graph_keeps_cycle_without_source_nodes` | thread 模式无源环图可被克隆 |
| `test_clone_graph_keeps_builtin_node_types` | 混合内置节点类型与边结构保持不变 |

```mermaid
flowchart LR
    G["TaskGraph<br/>全部已注册节点"] --> CN["clone_node<br/>TaskExecutor / TaskSplitter / TaskRouter"]
    CN --> CG["clone_graph<br/>set_nodes + connect"]
    CG --> EC["clone_event_client<br/>独立事件客户端"]
    CG --> OUT["结构一致<br/>对象独立"]
```

## 运行方式

```bash
# 全部执行
pytest tests/benchmark/test_clone.py -v

# 仅运行单个节点克隆测试
pytest tests/benchmark/test_clone.py -k "clone_node" -v

# 仅运行图克隆测试
pytest tests/benchmark/test_clone.py -k "clone_graph" -v

# 仅运行拆分器 / 路由器克隆测试
pytest tests/benchmark/test_clone.py -k "splitter or router" -v
```

## 性能参考

| 测试类 | 耗时 |
|--------|------|
| `TestUtilClone` | 亚秒级（纯内存对象构造，无 I/O） |

## 重要细节

- 克隆图后通过 `get_order_graph()` 返回的 `OrderGraph` 验证节点集合与出边邻接表；访问 `get_source_nodes()` 会同时触发克隆图的 `_build_analysis`。
- `clone_graph` 不再依赖源节点遍历，而是以 `graph.get_nodes()` 为入口，因此孤立节点与无源环图都能被复制。
- 克隆图会重建所有边：遍历 `graph.order_graph.out_edges`，跳过空邻接表，再用克隆节点重新 `connect()`。
- `LocalEventClient` 独立验证确保克隆图拥有独立的事件总线，避免运行时状态互相干扰；节点克隆同样不复制观察者，避免带计数器的观察者在两张图上重复计数。

## 注意事项

- 克隆工具用于 `benchmark_graph` / `benchmark_executor` 内部复制图或节点，以隔离不同 `graph_mode × execution_mode` 组合的执行状态。
- 源码文件末尾保留了一行历史遗留注释，指向已不存在的 `tests/utils/test_utils_clone.py`；请以上方 `pytest` 命令为准。
- 相关实现位于 `src/celestialflow/benchmark/util_clone.py`。
