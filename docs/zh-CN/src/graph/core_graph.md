# src/celestialflow/graph/core_graph.py

> 📅 最后更新日期: 2026/12/18

`TaskGraph` 是 CelestialFlow 的核心调度器，负责管理一组任务节点（`BaseTaskNode` 派生对象，公共 API 包括 `TaskExecutor`、`TaskSplitter`、`TaskRouter`）的依赖关系、执行流程与生命周期。

> 注意：`TaskGraph` 是一次性对象。一次 `start()` / `start_async()` / `run()` 完成后，不保证当前实例可被安全重置并再次启动；如需重复执行同一流程，请重新创建新的 `TaskGraph` 和关联任务节点。

## 关键数据结构

`TaskGraph` 内部使用 `node_dict: dict[str, AnyTaskNode]` 维护所有节点的映射，队列连接在 `connect()` 阶段通过节点的 `connect_to()` 建立。图分析基于内部维护的 `OrderGraph` 实例（`self.order_graph`），其 `out_edges` / `in_edges` 是入/出边邻接表引用视图。

除图结构外，`TaskGraph` 还持有两个运行期 hub：

| 字段 | 类型 | 说明 |
|------|------|------|
| `observers` | `ObserverHub` | 图级观察者 hub；`add_observer()` 注册，`_inject_observers()` 注入每个节点 |
| `_tickers` | `TickHub` | 图级节拍 hub；`add_ticker()` 注册，`inject_tickers()` 收纳每个节点的 hub |
| `ctree_client` | `EventClient` | 图级共享事件客户端，`set_ctree()` 设置并下发给节点 |

图分析结果全部为**私有字段**，只能通过公开方法访问：

| 私有字段 | 类型 | 对应的公开访问方法 |
|---------|------|------------------|
| `_source_names` | `list[str]` | `get_source_nodes()` |
| `_is_dag` | `bool` | `is_dag()` |
| `_layers_dict` | `dict[int, list[str]]` | `get_layers()` |
| `_analysis_dirty` | `bool` | 无（内部缓存失效标记） |

> 这三个字段不再是公开属性。旧写法 `graph.source_names`、`graph.is_dag`、`graph.layers_dict` 已不可用；其中 `is_dag` 已改为**方法调用** `graph.is_dag()`，请勿按布尔属性使用（未加括号时得到的是绑定方法对象，恒为真值）。

## 图分析惰性重建

`TaskGraph` 不在构造时计算图分析结果，而是采用「惰性 + 脏标记」策略：

- `_init_state()` 把 `_analysis_dirty` 初始化为 `True`。
- `get_source_nodes()` / `is_dag()` / `get_layers()` 在返回前都会调用 `_build_analysis()`；后者仅在 `_analysis_dirty is True` 时真正重算，否则直接返回缓存。
- 任何可能改变图结构或分析语义的构建期操作都会把 `_analysis_dirty` 置为 `True`：
  - `set_nodes()`（新增节点）
  - `connect()`（新增边）
  - `set_graph_mode()`（`serial` 模式下的环检测语义随之变化）
  - `set_node_execution_mode()`（节点执行模式变化）
- `_build_analysis()` 计算完成后把 `_analysis_dirty` 置回 `False`。
- `run()` / `run_async()` 在启动前会先调用一次 `_build_analysis()`，因此串行执行阶段可以直接使用已建好的 `_layers_dict`。

```mermaid
stateDiagram-v2
    [*] --> Dirty: _init_state
    Dirty --> Clean: _build_analysis()
    Clean --> Dirty: set_nodes / connect / set_graph_mode / set_node_execution_mode
    Clean --> Clean: get_source_nodes / is_dag / get_layers（命中缓存）
```

## 初始化

```python
class TaskGraph:
    def __init__(self, name: str, graph_mode: str = "serial"): ...
```

### 参数说明

- **name**: 任务图名称（必填）
- **graph_mode**: 图执行模式
  - `serial`（默认）: 串行执行，按层级（`get_layers()`）拓扑序逐层执行
  - `thread`: 线程并发执行，每个节点在独立线程中启动
  - `async`: 异步并发执行，需要在已运行事件循环的上下文中调用（见 [`start_async`](#start_async)）

`__init__` 依次调用 `_init_state()`、设置 `self.name`、`set_graph_mode()` 与 `set_ctree(LocalEventClient())`。

## 图构建

### set_nodes

```python
def set_nodes(self, nodes: list[AnyTaskNode]) -> None:
    """
    添加节点到任务图中。注册节点、写入 OrderGraph，并注入图级事件客户端。

    :param nodes: 待添加的节点列表
    :raises DuplicateNodeError: 存在重复的节点名称
    """
```

注册完成后会把 `_analysis_dirty` 置为 `True`，下次读取分析结果时才会重算。

### connect

```python
def connect(
    self,
    from_nodes: list[AnyTaskNode],
    to_nodes: list[AnyTaskNode],
) -> None:
    """
    建立超边连接：from_nodes 中的每个节点连接到 to_nodes 中的每个节点。
    内部调用 from_node.connect_to(to_node) 完成队列连接，并向 order_graph 添加边。

    :param from_nodes: 上游节点列表
    :param to_nodes: 下游节点列表
    :raises NodeNotFoundError: 任一端节点未注册
    """
```

连接完成后同样把 `_analysis_dirty` 置为 `True`。

## 配置方法

### set_graph_mode

```python
def set_graph_mode(self, graph_mode: str) -> None:
    """
    设置图执行模式，可选值为 'serial'、'thread' 或 'async'。

    :raises InvalidOptionError: graph_mode 不在合法集合中
    """
```

设置成功后把 `_analysis_dirty` 置为 `True`。

### set_node_execution_mode

```python
def set_node_execution_mode(self, execution_mode: str) -> None:
    """
    批量设置所有节点的 execution_mode（'serial'、'thread' 或 'async'）。
    仅把 _analysis_dirty 置为 True；实际的图分析重算在下次读取分析结果时发生。
    """
```

### set_ctree

```python
def set_ctree(self, ctree_client: EventClient) -> None:
    """
    设置任务图共享的事件客户端。
    传入后会同步下发给当前图中的所有节点。
    """
```

> 默认情况下，`TaskGraph` 会在内部使用 `LocalEventClient()` 生成本地递增事件 ID，因此即使没有安装 `celestialtree`，核心执行链路也可以正常工作。
>
> 如果你希望把事件上报到 CelestialTree，需要先额外安装 `celestialtree`，再自行构造对应客户端实例并传给 `set_ctree()`。

## 观察者

### add_observer

```python
def add_observer(self, observer: Observer) -> None:
    """
    注册图级观察者。

    图级观察者会收到图中所有节点的事件；该注册仅在 run() / run_async()
    路径下生效（这两个入口会把图级 hub 注入每个节点）。
    """
```

图级观察者经 `_inject_observers()` 注入每个节点，注入的是 hub 对象本身，因此运行期往图级 hub 增删观察者会立即对所有节点生效。注入必须在灌入初始任务之前完成，否则初始任务的输入事件不会分发给图级观察者。

### get_observers

```python
def get_observers(self) -> ObserverHub:
    """返回图级观察者 hub，供节点以外的协作者以观察者形式发布事件。"""
```

## 节拍器

### add_ticker

```python
def add_ticker(self, ticker: Ticker) -> None:
    """
    注册图级 ticker。

    图级 ticker 会收到整个图运行期间的节拍；该 hub 还会在 run() / run_async()
    中收纳每个节点自身的 hub，因此图级 get_tickers() 可以递归找到节点级 ticker。

    :param ticker: 要注册的 ticker 实例
    """
```

### get_tickers

```python
def get_tickers(self) -> TickHub:
    """返回图级节拍 hub；运行期包含图级 ticker 与每个节点的 hub。"""
```

### inject_tickers

```python
def inject_tickers(self) -> None:
    """
    将每个节点的节拍 hub 收进图级 hub。

    注入的是 hub 对象本身，因此运行期往节点 hub 增删 ticker 会立即被图级时钟覆盖。
    重复调用是幂等的：已注册的节点 hub 不会被再次加入，避免同一拍被重复分发。
    """
```

`TaskGraph` 自身**不持有时钟**。它只持有一棵节拍树（`_tickers` 为根，节点 hub 为枝），时间源由装配层的 `TickClock` 在 `run()` / `run_async()` 上下文中创建并驱动。`run()` / `run_async()` 会在灌入初始任务前调用 `inject_tickers()`，因此节点在启动时就已接入图级节拍。

```python
from celestialflow import TaskGraph, Ticker, TickEvent

class Countdown(Ticker):
    """每 2 拍打印一次节拍序号。"""

    tick_period = 2

    def on_tick(self, event: TickEvent) -> None:
        print(f"tick seq={event.seq}")

graph = TaskGraph(name="TickerDemo")
graph.add_ticker(Countdown())
```

## 图分析

### _build_analysis

```python
def _build_analysis(self) -> None:
    """
    按需分析任务图，计算源节点、是否为 DAG 与层级信息。

    :raises ConfigurationError: serial 模式下图含环（非 DAG）时触发
    """
```

行为要点：

1. `_analysis_dirty is False` 时直接返回，不重复计算。
2. 依次执行 `source_nodes()` → `is_dag()`（`util_order_graph` 中的模块级函数）→ `compute_node_levels()` → `cluster_by_value_sorted()`，结果写入 `_source_names` / `_is_dag` / `_layers_dict`。
3. 把 `_analysis_dirty` 置为 `False`。
4. 若图含环且 `graph_mode == "serial"`，抛出 `ConfigurationError`，提示改用 `thread` 或 `async`。

> 该方法是幂等的「缓存重建入口」，不应由外部直接调用；公开读取请使用 `get_source_nodes()` / `is_dag()` / `get_layers()`。

## 启动执行

### _run_resources

```python
def _run_resources(
    self,
    log_level: str,
    interval: float,
    report: ReportConfig | None,
) -> AbstractContextManager[None]:
    """
    按是否持有上报配置选择运行期资源入口。

    report is None 时返回 run_local_resources(...)；
    否则返回 run_reporting_resources(...)，并以图自身作为远程任务注入目标。
    两个入口都会一并启动图级节拍 hub 与时钟；上报入口还会把上报 ticker 注册进该 hub。
    """
```

`_run_resources()` 只做「选入口」这一件事，真正的装配与收尾由 `assembly/core_run.py` 中的两个上下文管理器完成；`run()` / `run_async()` 通过 `with self._run_resources(...)` 统一管理资源生命周期。

### run

```python
def run(
    self,
    init_tasks_dict: Mapping[str, Iterable[Any]],
    *,
    if_put_signal: bool = True,
    log_level: str = DEFAULT_LOG_LEVEL,  # 默认 "INFO"
    interval: float = DEFAULT_TICK_INTERVAL,  # 默认 1.0 秒
    report: ReportConfig | None = None,
) -> None:
    """
    运行任务图。流程：
    1. 调用 _build_analysis() 构建（或复用）图分析缓存
    2. 调用 _inject_observers() 注入图级观察者 hub
    3. 调用 inject_tickers() 把节点节拍 hub 收进图级 hub
    4. 在 _run_resources(...) 上下文中：
       a. inject_tasks(init_tasks_dict) 注入初始任务
       b. if_put_signal=True 时 inject_terminations(self._source_names) 向源节点注入终止信号
       c. start() 启动执行
    """
```

参数说明：

| 参数 | 类型 | 默认值 | 说明 |
|------|------|:------:|------|
| `init_tasks_dict` | `Mapping[str, Iterable[Any]]` | 必填 | 键为节点名称，值为该节点的任务可迭代对象；每个值只会被遍历一次 |
| `if_put_signal` | `bool` | `True` | 是否在注入任务后自动向源节点（`_source_names`）补发终止信号 |
| `log_level` | `str` | `DEFAULT_LOG_LEVEL`（`"INFO"`） | `LogObserver` 的日志过滤级别，大小写不敏感，首尾空白会被忽略 |
| `interval` | `float` | `DEFAULT_TICK_INTERVAL`（`1.0` 秒） | 时钟基准周期；各 ticker 以自身 `tick_period` 缩放实际周期 |
| `report` | `ReportConfig \| None` | `None` | 远程上报配置；`None` 表示不上报 |

- 注入阶段由 `inject_tasks()` / `inject_terminations()` 完成：两者都先为图中存在的节点尽力注入，再对未知节点统一抛出 `UnknownNodeError`，因此单个未知节点不会导致其余节点已注入的数据被丢弃。
- `raises InvalidOptionError`: `log_level` 不在允许的级别集合中时（由 `_run_resources()` 所选上下文内部的 `normalize_log_level()` 抛出）。
- 运行期异常（含注入阶段抛出的 `UnknownNodeError`、执行阶段异常与收尾阶段异常）会被收集为 `error_list`，最终以 `ExceptionGroup("Errors occurred during run", ...)` 抛出。

```python
from celestialflow import TaskExecutor, TaskGraph
from celestialflow.runtime import ReportConfig

node = TaskExecutor("S1", func=lambda x: x + 1)
graph = TaskGraph(name="MyGraph", graph_mode="thread")
graph.set_nodes([node])

graph.run(
    {node.get_name(): [1, 2, 3]},
    log_level="DEBUG",
    report=ReportConfig(url="http://127.0.0.1:5005"),  # 传 None 表示不上报
)
```

运行期的观察者注入、`metrics` / `lifecycle` / `log` 观察者的创建与启停，以及节拍时钟的驱动，统一由 `_run_resources()` 选中的上下文管理：

- `report=None`：调用 `run_local_resources()`，注册 `MetricsObserver` / `LifecycleObserver` / `LogObserver`，并用 `TickClock(interval, self._tickers)` 驱动图级节拍 hub。
- `report=ReportConfig(...)`：调用 `run_reporting_resources()`，在此基础上额外创建 `PushObserver`，并把 `SnapshotTicker`（按拍推送状态快照）与 `InjectionTicker`（按拍从远端拉取注入任务）注册进图级节拍 hub。

收尾顺序固定为 `clock.stop()` → `tickers.stop()` → `observers.stop()`，保证推送通道关闭前不会再有快照入队。

### run_async

```python
async def run_async(
    self,
    init_tasks_dict: Mapping[str, Iterable[Any]],
    *,
    if_put_signal: bool = True,
    log_level: str = DEFAULT_LOG_LEVEL,
    interval: float = DEFAULT_TICK_INTERVAL,
    report: ReportConfig | None = None,
) -> None:
    """异步版本的 run()，注入后调用 start_async()。参数与资源上下文含义和 run() 一致。"""
```

### restore_db

```python
def restore_db(
    self,
    db_path: str | Path,
    statuses: Iterable[str] | None = None,
    *,
    filter_by_error_type: bool = False,
    if_put_signal: bool = True,
    log_level: str = DEFAULT_LOG_LEVEL,
    interval: float = DEFAULT_TICK_INTERVAL,
    report: ReportConfig | None = None,
) -> None:
    """
    从 sqlite 持久化库中读取任务，按持久化记录中的节点名分组后启动任务图。

    :param db_path: sqlite 数据库文件路径
    :param statuses: 记录状态过滤列表，默认 ``["failed", "pending"]``
    :param filter_by_error_type: 是否按各节点的 ``retry_exceptions`` 过滤
        ``error_type``，默认 ``False``
    :param if_put_signal: 是否在恢复任务注入后为所有源节点补发终止信号，默认 True
    :param log_level: 日志过滤级别，默认 ``DEFAULT_LOG_LEVEL``
    :param interval: 时钟基准周期（秒），默认 ``DEFAULT_TICK_INTERVAL``
    :param report: 远程上报配置；``None`` 表示不上报，默认 ``None``
    """
```

恢复流程：

1. 调用 `load_tasks_grouped_by_node(db_path, statuses)`（来自 `persist.util_sqlite`）得到 `{节点名: [记录, ...]}`。
2. 遍历每组记录时，若节点名不在 `self.node_dict` 中则 `continue` 跳过——即**不再对图中已不存在的节点回放任务**，避免因拓扑变更后的陈旧记录导致注入失败。
3. `filter_by_error_type=True` 时按 `node.get_retry_error_type_names()` 过滤 `error_type`，`status == "pending"` 的记录始终保留。
4. 汇总为 `tasks` 后复用 `run()`，并把 `if_put_signal` / `log_level` / `interval` / `report` 原样透传。

> 由于第 2 步只做跳过不做报错，恢复时若数据库中的节点名与当前图不一致，多余记录会被静默丢弃，请自行确认图结构与持久化数据一致。

### 生命周期约束

- `TaskGraph` 内部会在启动过程中建立运行期队列连接、前驱绑定、线程引用和状态快照。
- 这些运行时资源设计上服务于一次完整执行，不承诺在运行结束后被安全清空并复用。
- 如果需要重新跑同一套拓扑，推荐重新实例化图对象与节点对象，而不是再次调用同一实例的 `run()`。

```python
from celestialflow import TaskExecutor, TaskGraph

node_a = TaskExecutor("A", func=lambda x: x + 1)
node_b = TaskExecutor("B", func=lambda x: x * 2)

graph = TaskGraph(name="MyGraph", graph_mode="thread")
graph.set_nodes(nodes=[node_a, node_b])
graph.connect([node_a], [node_b])
graph.run({node_a.get_name(): [1, 2, 3, 4, 5]})
```

### start

```python
def start(self) -> None:
    """
    启动任务图（同步入口）。
    根据 graph_mode 选择 _execute_nodes_serial() 或 _execute_nodes_thread()；
    其它模式抛出 InvalidOptionError。
    启动与收尾阶段的异常会聚合为 ExceptionGroup 抛出。
    """
```

`start()` 先记录 `start_perf = time.perf_counter()`，再调用 `prepare_start()`，最后在 `finally` 中调用 `finish_start(start_perf)`。

### start_async

```python
async def start_async(self) -> None:
    """
    异步启动任务图。要求 graph_mode='async'，否则抛出 InvalidOptionError。
    与同步 start() 的区别：
    - async 执行模式的节点走协程（node.start_async()），不会在节点内部再调用 asyncio.run；
    - serial / thread 执行模式的节点通过 asyncio.to_thread 在独立线程中运行。
    """
```

### prepare_start / finish_start

```python
def prepare_start(self) -> None:
    """
    启动前准备：投递 GraphStartEvent。调用方应保证在 finally 中
    执行 finish_start() 完成收尾。
    """


def finish_start(self, start_perf: float) -> list[Exception]:
    """
    启动后收尾：遍历所有节点调用 drain_task_queue() 收集未消费任务，
    投递 GraphEndEvent，清理线程引用，返回收集到的异常列表。
    """
```

`prepare_start()` 通过 `observers.on_event()` 投递的 `GraphStartEvent` 字段：`graph`、`graph_mode`、`is_dag`（`self.is_dag()`）、`nodes`、`edges`、`source_nodes`、`node_meta`、`timestamp`（`time.time()`）。事件中**不包含** `class_name`；节点类名只在 `node_meta` 的每一项里出现。`timestamp` 在真正开始执行时才取 `time.time()`，`TaskGraph` 不再维护 `self.start_time` 实例字段。

`finish_start()` 中 `elapsed` 由 `time.perf_counter() - start_perf` 计算，结束后清空 `self._threads`。

`lifecycle` / `log` 观察者与节拍时钟的启停由外层 `_run_resources()` 上下文统一管理，本方法只负责图对象自身的收尾逻辑。

### _execute_nodes_serial / _execute_nodes_thread / _execute_nodes_async

```python
def _execute_nodes_serial(self) -> None:
    """按层级（self._layers_dict）拓扑序逐层、逐个串行执行（层间按层级升序、层内按注册顺序）。"""


def _execute_nodes_thread(self) -> None:
    """每个节点在独立守护线程中启动，最后统一 join。"""


async def _execute_nodes_async(self) -> None:
    """全图并发执行（asyncio.gather）。"""
```

`_execute_nodes_serial()` 直接读取 `_layers_dict`，依赖 `start()` 之前 `_build_analysis()` 已经完成计算（`prepare_start()` 中的 `is_dag()` 调用即会触发）。

### _execute_node / _execute_node_async

```python
def _execute_node(self, node: AnyTaskNode) -> None:
    """
    在同步图启动路径下执行单个节点。
    - async 节点走 asyncio.run(node.start_async())
    - 其他节点走 node.start()
    """


async def _execute_node_async(self, node: AnyTaskNode) -> None:
    """
    异步执行单个节点：async 走协程，其余走 asyncio.to_thread(node.start)。
    """
```

## 查询接口

| 方法 | 返回类型 | 说明 |
|------|---------|------|
| `get_nodes()` | `list[str]` | 按注册顺序返回所有节点名称 |
| `get_edges()` | `dict[str, list[str]]` | 出边邻接表（与内部 `OrderGraph` 共享引用，调用方应只读） |
| `get_node_meta()` | `dict[str, dict[str, Any]]` | 各节点的构建期元信息 |
| `get_source_nodes()` | `list[str]` | 源节点名称列表（返回前按需触发图分析） |
| `is_dag()` | `bool` | 是否为有向无环图（返回前按需触发图分析） |
| `get_layers()` | `dict[int, list[str]]` | `{层级: 节点名称列表}`（返回前按需触发图分析） |
| `get_order_graph()` | `OrderGraph` | 内部有序有向图实例 |
| `get_observers()` | `ObserverHub` | 图级观察者 hub |
| `get_tickers()` | `TickHub` | 图级节拍 hub（运行期含节点 hub） |
| `get_metrics()` | `MetricsView \| None` | 图级指标只读视图；尚未开始运行时返回 `None` |

```python
from celestialflow import TaskExecutor, TaskGraph

a = TaskExecutor("A", func=lambda x: x + 1)
b = TaskExecutor("B", func=lambda x: x * 2)
graph = TaskGraph(name="Demo", graph_mode="thread")
graph.set_nodes([a, b])
graph.connect([a], [b])

print(graph.get_source_nodes())  # ['A']
print(graph.is_dag())  # True（注意是方法调用）
print(graph.get_layers())  # {0: ['A'], 1: ['B']}
```

> 语义细节：`get_source_nodes()` 返回的是「每个源 SCC 的一个代表节点」（由 `util_order_graph.source_nodes()` 得到），因此含环图不会返回环上的全部节点；`get_layers()` 中同一 SCC 内的节点共享同一层级。三者返回的 `list` / `dict` 都是缓存对象本身，调用方应只读。

### get_metrics

```python
def get_metrics(self) -> MetricsView | None:
    """
    获取图级指标只读视图。

    图开始运行后，装配层会在图级 hub 注册指标观察者并汇总所有节点的事件；
    运行期间与运行结束后都可读取，尚未开始运行时返回 None。
    """
```

返回值通过 `self.observers.find(MetricsObserver)` 取得；`MetricsView` 提供 `get_node_metrics(node)` 与 `get_graph_metrics()` 两个只读入口（见 `runtime/util_types.md`）。

### 注入接口

```python
def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None:
    """
    按节点名将注入任务写入待执行队列。先尽力注入存在的节点，再对未知节点统一报错。

    :param tasks: 节点名到任务可迭代对象的映射，每个值只会被遍历一次
    :raises UnknownNodeError: 存在图中不存在的目标节点
    """


def inject_terminations(self, nodes: Sequence[str]) -> None:
    """
    向指定节点注入终止信号。先尽力注入存在的节点，再对未知节点统一报错。

    :raises UnknownNodeError: 存在图中不存在的目标节点
    """
```

> `inject_tasks` / `inject_terminations` 采用"先尽力注入、后集中报错"策略，因此单个未知节点不会导致其余节点的任务/终止信号被丢弃。这两个接口是运行期远端注入（上报入口中的 `InjectionTicker`）的落点。

### get_node_meta 说明

返回各节点的构建期元信息，这些字段在运行期固定不变，随图结构一次性上报，不进入每轮状态推送：

```python
{
    node_name: {
        "class_name": ...,  # 节点类名
        "execution_mode": ...,  # 执行模式
        "max_workers": ...,  # 最大并发工作数
    }
}
```

### 图级事件（观察者）

`TaskGraph` 在 `prepare_start()` / `finish_start()` 阶段通过 `observers.on_event(...)` 向观察者 hub 投递 `GraphStartEvent` 与 `GraphEndEvent`。图分析信息（图名、模式、启动时间、`is_dag`、节点/边/源节点列表、节点元信息等）在启动事件中一次性上报；运行时监控建议通过 `add_observer()` 注册图级观察者完成，而非依赖单个节点轮询。

| 事件 | 字段 |
|------|------|
| `GraphStartEvent` | `graph`、`graph_mode`、`is_dag`、`nodes`、`edges`、`source_nodes`、`node_meta`、`timestamp` |
| `GraphEndEvent` | `graph`、`elapsed`、`timestamp` |

## 生命周期图

```mermaid
flowchart TD
    INIT[__init__] --> INIT_STATE[_init_state]
    INIT_STATE --> BUILD[set_nodes + connect]
    BUILD --> PREPARE[prepare_start<br/>投递 GraphStartEvent]
    PREPARE --> START[start / start_async]
    START -->|serial| SER[_execute_nodes_serial]
    START -->|thread| THR[_execute_nodes_thread]
    START -->|async| ASY[_execute_nodes_async]
    SER --> FINISH[finish_start]
    THR --> FINISH
    ASY --> FINISH
    FINISH -->|drain_task_queue| DRAIN[收集未消费任务]
    DRAIN --> END[图执行完成]

    RUN[run / run_async] -->|_build_analysis<br/>_inject_observers<br/>inject_tickers| RES[_run_resources<br/>→ run_local_resources / run_reporting_resources]
    RES -->|inject_tasks| PUT[node.put_task]
    RES -->|inject_terminations| SIGNAL[源节点终止信号]
    RES -->|TickClock 驱动| TICK[图级 TickHub<br/>含节点 hub]
```

## 图执行模式详解

### serial 模式

```
按 get_layers() 层级拓扑序逐层同步执行 node.start() → 数据通过队列流动 → 终止信号到达后停止
```

- 按层级（拓扑序）逐层同步执行，层内按注册顺序
- 默认模式
- 图含环时会在 `_build_analysis()` 抛出 `ConfigurationError`

### thread 模式

```
为每个节点启动独立线程 → node.start() → join 全部线程
```

- 最大化并行度
- 适用场景：CPU/IO 混合型并发流水线

### async 模式

```
异步执行所有节点（asyncio.gather）→ 需在已有事件循环中调用 start_async()
```

- 全图并发协程执行
- `serial` / `thread` 模式下的节点通过 `asyncio.to_thread` 在独立线程中运行，避免阻塞事件循环
- 适用场景：需要与其它异步系统集成

## 非 DAG 图的注意事项

对于有环图（`TaskLoop` / `TaskWheel` 等），若 `graph_mode='serial'` 且图含环（非 DAG），
`_build_analysis` 会抛出 `ConfigurationError`，提示切换到 `thread` 或 `async` 模式。

若在 `thread` / `async` 模式下使用有环图，建议在 `run` 时设置 `if_put_signal=False`，
由外部显式注入 `TerminationSignal` 控制停止时机，否则终止信号可能让部分节点在收到
上游数据前提前退出。

```python
# 环图：run() 会一直阻塞，需在外部条件满足时注入终止
# loop = TaskLoop(name="Loop", nodes=[n1, n2, n3])
# loop.run({n1.get_name(): tasks}, if_put_signal=False)
# 另一个线程或回调中：
# loop.inject_terminations([n1.get_name(), n2.get_name(), n3.get_name()])
```

## 使用示例

### 最小可运行示例

```python
from celestialflow import TaskExecutor, TaskGraph


def stage_a(x: int) -> int:
    return x + 1


def stage_b(x: int) -> int:
    return x * 2


a = TaskExecutor("A", func=stage_a)
b = TaskExecutor("B", func=stage_b)

graph = TaskGraph(name="Demo", graph_mode="thread")
graph.set_nodes([a, b])
graph.connect([a], [b])

graph.run({a.get_name(): [1, 2, 3]})

print(graph.get_source_nodes())
print(graph.is_dag())
print(graph.get_layers())
```

### 启用远程上报与日志级别

```python
from celestialflow import TaskExecutor, TaskGraph
from celestialflow.runtime import ReportConfig

a = TaskExecutor("A", func=lambda x: x + 1)
graph = TaskGraph(name="Reported", graph_mode="thread")
graph.set_nodes([a])

graph.run(
    {a.get_name(): [1, 2, 3]},
    log_level="DEBUG",
    report=ReportConfig(),  # 默认 http://127.0.0.1:5005
)
```

> `report` 只要非 `None` 即启用上报：需要该地址上确有接收服务（否则推送失败会被记为 `ReporterError`），且 `ReportConfig` 在构造时就会校验地址合法性（非 `http` / `https` 会抛 `ConfigurationError`）。

## 未消费任务处理

`finish_start()` 中通过遍历 `node_dict` 调用每个节点的 `drain_task_queue()` 收集所有剩余任务，
将其标记为 `UnconsumedError` 并通过持久化层（lifecycle / log）按日期组织的 sqlite
持久化文件中记录失败信息。
