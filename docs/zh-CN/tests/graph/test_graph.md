# tests/graph/test_graph.py

> 📅 最后更新日期: 2026/12/18

## 作用
全面验证 `TaskGraph` 及其各种拓扑子类（`TaskChain`、`TaskCross`、`TaskGrid`）的核心功能，涵盖同步/异步/线程执行、指标只读视图获取、任务与终止信号注入、错误传播、SQLite 回放、运行时快照计数、拓扑分析、执行模式矩阵、源节点推导（含 SCC）、含环图行为，以及图级/节点级 ticker 的驱动、递归查找、幂等注入与循环注册拒绝。

## 核心测试对象
- `TaskGraph`: 通用任务图容器
- `TaskChain`, `TaskCross`, `TaskGrid`: 预定义拓扑结构
- `TaskExecutor`: 图节点定义
- `TaskGraph.inject_tasks` / `inject_terminations`: 按节点名注入任务与终止信号的入口
- `TaskGraph.get_metrics` / 节点 `get_metrics`: 指标只读视图（`MetricsView`）入口，运行前返回 `None`，运行后可按节点名读取指标
- `TaskGraph.add_ticker` / `get_tickers` / `inject_tickers`: 图级节拍 hub 的注册、查询与节点 hub 收纳入口
- `run` / `run_async` / `start` / `start_async` / `restore_db`: 图运行入口

## 测试范围

### 汇总表

| 测试类 | 用例数 | 覆盖点 |
|--------|--------|--------|
| `TestTaskGraphBasic` | 13 | set_ctree 更新已有节点、未知节点名称查找异常、两节点 DAG、`get_metrics` 只读视图获取、只读映射与一次性可迭代对象输入、未知节点注入的 `ExceptionGroup`、扇出、扇入、错误传播、DB 回放、DB 错误类型过滤回放、DB 保留 pending 记录、finish 后统一抛出异常组 |
| `TestTaskGraphSnapshotCounts` | 3 | fan-in 上游计数、fan-out 下游计数、metrics 推导 `processed`/`pending` |
| `TestTaskGraphAsync` | 6 | async 模式两节点、扇出、扇入、错误传播、async execution_mode、async finish 后统一抛出异常组 |
| `TestTaskGraphStructure` | 3 | Chain、Cross、Grid 结构 |
| `TestTaskGraphAnalysis` | 5 | 节点元信息、getter 按需构建分析、结构变更后自动重建缓存、DAG 检测、层级计算 |
| `TestNodeExecutionMatrix` | 7 | serial/thread/async graph_mode × serial/thread/async execution_mode |
| `TestTaskGraphThread` | 6 | thread 模式两节点、扇出、扇入、错误传播、lambda、线性链调度 |
| `TestSourceNodes` | 5 | 线性图 source、扇入 source、菱形图 source、单源 SCC 代表点、多源 SCC 各返回一点 |
| `TestCyclicGraph` | 3 | serial 模式含环图抛错、含环图 `is_dag()` 检测、环内同层 + 尾巴层级 |
| `TestTaskGraphReporterCapabilities` | 3 | `inject_tasks` / `inject_terminations` 注入并处理未知节点 |
| `TestGraphTickers` | 4 | 运行期图级/节点级 ticker 驱动、`find` 递归查找、`inject_tickers` 幂等、hub 循环注册拒绝 |
| **合计** | **58** | |

> **说明**: 此处统计的是 `test_graph.py` 中的测试类。`TaskLoop` 和 `TaskWheel` 的专用测试在 `test_structure.py`。

### 关键测试流程

#### 基础拓扑执行
```mermaid
graph LR
    A[node1<br/>add_one] -->|fan-out| B[sink_a<br/>double]
    A -->|fan-out| C[sink_b<br/>to_str]
    B -->|fan-in| D[merge<br/>to_str]
    C -->|fan-in| D
```

- **两节点 DAG** (`test_graph_dag_two_nodes`): 验证 A→B 数据流正确，两节点各成功 3 个。
- **指标视图获取** (`test_get_metrics_returns_view_after_run`): 运行前 `graph.get_metrics()` 返回 `None`；运行后返回非空 `MetricsView`，其 `get_node_metrics("s1").succeeded == 2`，并且图调度下 `node1.get_metrics() is metrics`（节点经嵌套图级 hub 拿到同一图级视图）。
- **只读映射与生成器输入** (`test_run_accepts_mapping_of_iterables`): `run()` 接受 `MappingProxyType` 这类只读映射，值可以是生成器等一次性可迭代对象（每个值只遍历一次），两节点各成功 3 个。
- **未知节点产生异常组** (`test_run_raises_exception_group_for_unknown_node`): `run({"s1": [1], "missing": [2]})` 抛出 `ExceptionGroup`，其中只包含一个 `UnknownNodeError`，且消息包含未知节点名 `missing`。
- **扇出** (`test_graph_fan_out`): 一个上游分发到多个下游，`sink_a` 和 `sink_b` 各成功 2 个。
- **扇入** (`test_graph_fan_in`): 多个上游汇聚到一个下游，merge 节点收到 4 个任务。
- **错误传播** (`test_graph_error_propagation`): 验证 `50` 触发 `ValueError` 不阻断流程，下游仅接收成功任务（node1 成功 2 / 失败 1，node2 成功 2 / 失败 0）。
- **DB 回放** (`test_graph_restore_db`): `restore_db` 默认读取 `failed` 与 `pending` 记录并按节点名分组回放。
- **DB 错误类型过滤** (`test_graph_restore_db_filters_error_type_when_enabled`): `restore_db(..., statuses=["failed"], filter_by_error_type=True)` 按各节点的 `retry_exceptions` 过滤 `error_type`。
- **DB 保留 pending 记录** (`test_graph_restore_db_filter_keeps_pending_records`): 过滤开启时 `pending` 记录仍继续回放。
- **未知节点名称异常** (`test_graph_node_lookup_unknown_node_raises`): 模拟按节点名查找失败的分支——`graph.node_dict.get("unknown_node")` 返回 `None` 后显式抛出 `NodeNotFoundError`，由 `pytest.raises` 捕获。该用例验证的是异常类型约定，而非某个图 API 的自动抛错行为（`run` 路径的未知节点由 `UnknownNodeError` + `ExceptionGroup` 覆盖）。
- **set_ctree 更新已有节点** (`test_set_ctree_updates_existing_nodes`): 先 `set_nodes` 再 `set_ctree` 时，已有节点也应共享同一事件客户端。
- **finish 后统一抛出异常组** (`test_start_raises_exception_group_after_finish`): 同步 `start` 在 `finish_start` 收尾后统一抛出收集到的 `ExceptionGroup`。

#### 快照边计数 (`TestTaskGraphSnapshotCounts`)
- `test_fan_in_upstream_counts`: 通过 `metrics_of(graph).get_node_metrics("merge").upstream_counts` 验证 fan-in 节点记录每个上游提供的任务数量（`{"src_a": 2, "src_b": 2}`），上游节点的 `downstream_counts` 对应一致。
- `test_fan_out_downstream_counts`: 通过 node metrics 的 `downstream_counts` 记录发往每个下游的数量，下游节点的 `upstream_counts` 对应一致。
- `test_snapshot_restores_processed_and_pending`: 图运行后 node metrics 快照推导 `processed` / `pending` / `succeeded`（`processed == 3`、`pending == 0`）。

#### 异步与并发 (`TestTaskGraphAsync`)
- async 模式下的两节点、扇出、扇入、错误传播与同步模式语义一致。
- `test_graph_async_execution_mode`: 验证 `graph_mode="async"` + `execution_mode="async"` 组合。
- `test_start_async_raises_exception_group_after_finish`: 异步 `start_async` 在 finish 后统一抛出异常组。

#### 执行模式矩阵 (`TestNodeExecutionMatrix`)
覆盖 `graph_mode` × `execution_mode` 全部 **7 种组合**：

| 用例 | graph_mode | execution_mode |
|------|-----------|----------------|
| `test_serial_serial` | serial | serial |
| `test_serial_thread` | serial | thread |
| `test_thread_serial` | thread | serial |
| `test_thread_thread` | thread | thread |
| `test_async_serial` | async | serial |
| `test_async_thread` | async | thread |
| `test_async_async` | async | async |

每个用例使用 5 个输入任务的两节点 DAG，各验证两节点各成功 5 个。

#### 图结构分析 (`TestTaskGraphAnalysis`)
- **节点元信息** (`test_get_node_meta_covers_all_nodes`): `get_node_meta()` 为每个节点给出 `class_name`、`execution_mode` 等构建期元信息。
- **按需构建** (`test_getters_build_analysis_on_demand`): 未显式 build 时，`get_nodes()` / `get_edges()` 直接读取底层 `OrderGraph`，`get_source_nodes()`、`is_dag()`、`get_layers()` 在返回前按需构建分析缓存，均可直接调用。
- **自动重建缓存** (`test_getters_refresh_analysis_after_connect`): `connect` 后 getter 应自动重建分析缓存，源节点与层级随之更新（`s1` 位于第 0 层、`s2` 位于第 1 层）。
- **DAG 检测** (`test_dag_detection`): `is_dag()` 方法应正确反映图是否有环。
- **层级计算** (`test_layer_computation`): 线性链 A→B→C 经 `get_layers()` 得到的分层为 {A:0, B:1, C:2}。

#### 复杂结构 (`TestTaskGraphStructure`)
| 结构 | 节点数 | 覆盖场景 |
|------|--------|---------|
| Chain | 3 链式 | 线性流水线，各节点成功 2 个 |
| Cross | 2×3 分层全连接 | 每个 layer2 节点收到来自 2 个 layer1 节点的各 1 个结果 |
| Grid | 2×2 网格 | 左上根处理 2 个任务，其余节点按传递累计 |

#### 线程模式 (`TestTaskGraphThread`)
验证 `graph_mode="thread"` 下的两节点串行、fan-out、fan-in、错误传播、lambda 函数支持及线性链调度。

#### 源节点推导 (`TestSourceNodes`)
5 个用例覆盖以下场景：

| 用例 | 拓扑 | 预期结果 |
|------|------|-------------|
| `test_source_nodes_linear` | A→B→C | `[A]` |
| `test_source_nodes_fan_in` | A→C, B→C | `{A, B}` |
| `test_source_nodes_diamond` | A→{B,C}→D | `[A]` |
| `test_source_nodes_cycle_returns_one_source_scc_member` | s1→s2→s3→s1 | 1 个环内代表点 |
| `test_source_nodes_returns_one_member_per_source_scc` | 两个不相交环汇聚到 s5 | 每个源 SCC 各 1 个代表点 |

#### 含环图 (`TestCyclicGraph`)
| 用例 | 验证点 |
|------|--------|
| `test_cyclic_serial_graph_raises` | serial graph_mode 下调用 `get_source_nodes()` 时含环图应抛出 `ConfigurationError`（匹配 `"TaskGraph contains a cycle while graph_mode='serial'"`） |
| `test_cyclic_is_dag_false` | s1→s2→s3→s1 的 `is_dag()` 应返回 `False` |
| `test_cyclic_layers` | `get_layers()` 中环内节点 (s1,s2,s3) 同层，尾巴 s4 在环层级 + 1 |

#### 注入能力 (`TestTaskGraphReporterCapabilities`)
- `test_inject_tasks_injects_valid_nodes_and_raises_for_missing`: `graph.inject_tasks({"s1": [1, 2], "missing": [9]})` 先为已存在节点 `s1` 注入任务，再对未知节点抛出 `UnknownNodeError`；已注入任务保留在队列中，随后 `graph.run({})` 消费它们，`s1` 成功 2 个。
- `test_inject_tasks_with_only_valid_nodes_does_not_raise`: 全部目标节点均存在时不抛错，`run({})` 后 `s1` 成功 2 个。
- `test_inject_terminations_injects_valid_nodes_and_raises_for_missing`: `graph.inject_terminations(["s1", "missing"])` 先为 `s1` 注入终止信号（节点侧 `put_signal()`），再对未知节点抛出 `UnknownNodeError`。用例注册一个 `Observer` 子类，覆写统一入口 `on_event`，用 `match event` 匹配 `TerminationInputEvent` 并记录 `event.node`，最终断言只有 `"s1"` 收到终止信号。

#### 节拍驱动 (`TestGraphTickers`)
- `test_graph_and_node_tickers_tick_during_run`: 图级 `add_ticker` 与节点级 `add_ticker` 在 `graph.run()` 期间都收到节拍；节点任务用 `time.sleep(0.1)` 拖延运行时间，以便 0.01 秒基准周期的时钟触发多次，断言两个 `_RecordingTicker.seqs` 均非空。
- `test_find_sees_graph_and_node_tickers`: 运行后 `graph.get_tickers().find(_RecordingTicker)` 返回图级 ticker，`node.get_tickers().find(_RecordingTicker)` 返回节点级 ticker；`find` 先查本层再递归进入嵌套 hub，因此本层注册优先。
- `test_inject_tickers_is_idempotent_across_runs`: 连续两次调用 `graph.inject_tickers()` 后，图级 hub 快照中的嵌套 `TickHub` 只包含 `node.get_tickers()` 一项，验证已注册的节点 hub 不会被重复加入。
- `test_graph_rejects_ticker_cycle_with_node_hub`: 先将节点 hub 注册进图级 hub，再反向 `node.add_ticker(graph.get_tickers())` 会因形成 hub 循环引用而抛出 `ConfigurationError`。

## 重要细节

### 运行与注入语义
`run()` / `run_async()` 的执行顺序为：`_build_analysis()` → `_inject_observers()` → `inject_tickers()` → `inject_tasks(init_tasks_dict)` → `if_put_signal` 为真时 `inject_terminations(self._source_names)` → `start()` / `start_async()`。`inject_tickers()` 把每个节点的 ticker hub 收进图级 hub，重复调用幂等；图级时钟统一驱动整棵节拍树。

- `inject_tasks` 的签名是 `Mapping[str, Iterable[Any]]`，每个值只被遍历一次，因此 `tuple`、生成器、`MappingProxyType` 均可直接传入。
- 两个注入方法都采用「先尽力注入、后统一报错」策略：单个未知节点不会导致其余节点的任务或终止信号被丢弃，最后统一抛出 `UnknownNodeError`（消息中列出全部未知节点）。
- `run` / `run_async` 会把注入或执行阶段抛出的异常收回 `ExceptionGroup("Errors occurred during run", [...])`，因此调用方看到的是聚合异常而非裸 `UnknownNodeError`。
- 终止信号注入的目标是分析阶段得到的源节点列表（`self._source_names`），节点侧统一走 `put_signal()`；图中不存在单独的源信号写入接口。

### 终止信号行为
- 含环图通过 `run()` 启动并注入任务（`run` 默认 `if_put_signal=True`，自动为源节点补发终止信号）以确保测试退出。
- serial graph_mode 下含环图调用 `get_source_nodes()` 时会触发 `ConfigurationError`（见 `test_cyclic_serial_graph_raises`）。

### 数据库回放
- 回放用例模块级辅助函数 `_insert_records(sqlite_path, records)` 通过 `connect_db` 建连与建表，再逐条调用 `insert_record(conn, record)` 写入，遇到重复 `input_event_id` 的 `sqlite3.IntegrityError` 时跳过，最后统一 `commit` 并关闭连接。
- `restore_db(db_path, statuses=None, *, filter_by_error_type=False, if_put_signal=True, log_level=DEFAULT_LOG_LEVEL, interval=DEFAULT_TICK_INTERVAL, report=None)`：`statuses` 默认 `["failed", "pending"]`；`filter_by_error_type` 为关键字参数，开启后按各节点 `get_retry_error_type_names()` 过滤 `error_type`，但 `pending` 记录始终保留；回放时数据库中不存在于图里的节点名会被直接跳过。

### Lambda 支持
线程模式下可使用 lambda 作为任务函数（`test_graph_thread_with_lambda`）。

### 测试装置与 patch
- `tmp_path`：3 个 DB 回放用例把 sqlite 文件建在 pytest 临时目录下，互不污染。
- `monkeypatch`：`test_start_raises_exception_group_after_finish` 与 `test_start_async_raises_exception_group_after_finish` 通过 `monkeypatch.setattr(graph, "prepare_start", crash_prepare)` 注入抛错函数，并把 `finish_start` 替换为返回 `[RuntimeError("finish failed")]` 的 lambda；由于 `prepare_start` 先抛错，`start()` / `start_async()` 不会继续执行任何节点，用例专注于异常收集顺序（`["prepare failed", "finish failed"]`）。
- `monkeypatch`（节拍用例）：`_patch_fast_clock(monkeypatch)` 把装配层 `core_run.TickClock` 替换为固定 0.01 秒周期的 `TickClock`，使长任务（`time.sleep`）运行期间能观察到多次节拍；同时测试不会真的等待默认节拍间隔。
- `_RecordingTicker`（定义于本文件）：`Ticker` 子类，覆写 `on_tick` 把 `event.seq` 追加到 `seqs`，用于断言 ticker 是否被驱动；`TestGraphTickers.test_find_sees_graph_and_node_tickers` 也以该类型作为 `find` 的匹配类型。
- `metrics_of`（定义于 `tests/conftest.py`）：调用目标对象的 `get_metrics()` 取回指标只读视图，若返回 `None` 则抛 `AssertionError`；本文件所有成功/失败/计数断言都经它读取。
- 模块级任务函数：同步 `add_one` / `double` / `to_str` / `add_offset_10`，异步 `async_add_one` / `async_double` / `async_to_str` / `async_add_offset_10`；其中带偏移的版本在 `x > 30` 时抛 `ValueError`，用于制造失败任务，`*_10` 包装则满足执行器「单参数可调用对象」约束。
- `_insert_records(sqlite_path, records)`：复用 `connect_db` / `insert_record` 直接写库，重复 `input_event_id` 触发 `sqlite3.IntegrityError` 时跳过，返回实际写入条数。

## 依赖

| 依赖 | 说明 |
|------|------|
| `pytest` | 测试框架 |
| `celestialflow` | `TaskGraph`, `TaskChain`, `TaskCross`, `TaskGrid`, `TaskExecutor` |
| `celestialflow.persist.util_sqlite` | `connect_db`, `insert_record`（DB 回放用例写入测试记录） |
| `celestialflow.runtime.util_errors` | `ConfigurationError`, `NodeNotFoundError`, `UnknownNodeError` |
| `celestialflow.runtime.util_event` | `LocalEventClient`（`set_ctree` 用例） |
| `celestialflow.observer` | `Event`、`Observer`、`TerminationInputEvent`（Reporter 注入用例通过 `on_event` 统一入口按事件类型分派） |
| `celestialflow.assembly` | `core_run`（节拍用例 patch `core_run.TickClock` 为 0.01 秒基准周期） |
| `celestialflow.ticker` | `TickClock`、`TickHub`、`TickEvent`、`Ticker`（节拍驱动、递归查找与循环注册拒绝） |
| 标准库 | `sqlite3`（`IntegrityError` 去重）、`types.MappingProxyType`（只读映射输入用例）、`time`（节拍用例用 `time.sleep` 延长运行时间） |
| `conftest` | `metrics_of`（经目标对象的 `get_metrics()` 取回指标只读视图供断言） |

## 运行方式

```bash
# 全部执行
uv run pytest tests/graph/test_graph.py -v

# 仅结构测试（含多线程）
uv run pytest tests/graph/test_graph.py::TestTaskGraphStructure -v

# 仅分析测试（最快，无任务执行）
uv run pytest tests/graph/test_graph.py::TestTaskGraphAnalysis -v

# 仅快照计数测试
uv run pytest tests/graph/test_graph.py::TestTaskGraphSnapshotCounts -v

# 仅注入能力测试
uv run pytest tests/graph/test_graph.py::TestTaskGraphReporterCapabilities -v

# 仅节拍相关测试
uv run pytest tests/graph/test_graph.py::TestGraphTickers -v
```

## 性能参考

| 测试 | 耗时 |
|------|------|
| `TestTaskGraphBasic` | < 0.5s（DB 回放用例约 0.1s，其余 < 0.05s） |
| `TestTaskGraphSnapshotCounts` | < 0.1s |
| `TestTaskGraphAsync` | < 0.1s |
| `TestTaskGraphStructure` | < 0.1s |
| `TestTaskGraphAnalysis` | < 0.1s |
| `TestNodeExecutionMatrix` | < 0.1s |
| `TestTaskGraphThread` | < 0.1s |
| `TestSourceNodes` | < 0.1s |
| `TestCyclicGraph` | < 0.1s |
| `TestTaskGraphReporterCapabilities` | < 0.1s |
| `TestGraphTickers` | ~0.2s（两个用例用 `time.sleep(0.1)` / `time.sleep(0.05)` 延长运行时间） |

> 整个文件（58 个用例）在当前开发机上约 1s 内完成。

## 相关文件

- `src/celestialflow/graph/core_graph.py`: `TaskGraph` 实现（含图级 ticker hub、`inject_tickers` 与 `get_metrics`）
- `src/celestialflow/graph/core_structure.py`: 图结构子类
- `src/celestialflow/ticker/core_hub.py`: `TickHub` 的注册、`find` 递归查找与循环引用拒绝
- `src/celestialflow/ticker/core_clock.py`: `TickClock`，节拍用例在装配层将其 patch 为快速时钟
- `tests/graph/test_structure.py`: TaskLoop / TaskWheel 专用测试
