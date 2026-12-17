# graph/core_graph.py
from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Any

from ..assembly import run_local_resources, run_reporting_resources
from ..node.util_types import AnyTaskNode
from ..observer import (
    GraphEndEvent,
    GraphStartEvent,
    MetricsObserver,
    Observer,
    ObserverHub,
)
from ..persist.util_sqlite import (
    load_tasks_grouped_by_node,
)
from ..runtime import ReportConfig
from ..runtime.util_errors import (
    ConfigurationError,
    DuplicateNodeError,
    InvalidOptionError,
    NodeNotFoundError,
    UnknownNodeError,
)
from ..runtime.util_event import EventClient, LocalEventClient
from ..runtime.util_format import cluster_by_value_sorted
from ..runtime.util_log_level import DEFAULT_LOG_LEVEL
from ..runtime.util_types import MetricsView
from ..ticker import DEFAULT_TICK_INTERVAL, Ticker, TickHub
from .util_order_graph import OrderGraph, compute_node_levels, is_dag, source_nodes


class TaskGraph:
    """任务图核心类，负责构建、连接和调度一组任务节点。

    注意：
    - ``start()`` / ``start_async()`` 为一次性调用；启动并运行完成后，不保证当前实例可
      被安全重置或重复启动。如需再次运行相同流程，请重新创建 TaskGraph 实例及其关联的
      节点对象。
    - 构建期方法（``set_nodes`` / ``connect`` / ``set_graph_mode`` / ``set_node_execution_mode`` 等）
      在启动前可多次调用，图分析缓存会随之按需重建（``_analysis_dirty`` 标记）。
    - 图与节点各自持有观察者 hub（``observers``）与节拍 hub（图级为 ``_tickers``，
      节点级为 ``tickers``）；运行期图级 hub 会收纳每个节点的节拍 hub，并由图级时钟统一驱动。
    """

    # ==== 类级类型注解 ====
    name: str
    graph_mode: str
    _threads: list[threading.Thread]
    node_dict: dict[str, AnyTaskNode]
    _analysis_dirty: bool
    _source_names: list[str]
    order_graph: OrderGraph
    observers: ObserverHub
    _tickers: TickHub
    ctree_client: EventClient
    _is_dag: bool
    _layers_dict: dict[int, list[str]]

    # ==== 初始化 ====

    def __init__(
        self,
        name: str,
        graph_mode: str = "serial",
    ) -> None:
        """
        初始化 TaskGraph 实例。

        TaskGraph 表示一组任务节点所构成的任务图，可用于构建并行、串行、
        分层等多种形式的任务执行流程。所有节点一次性调度并发执行，依赖关系通过
        队列流自动控制。

        生命周期说明：
        - 当前 TaskGraph 实例为一次性对象。
        - 完成一次 start() / start_async() 后，不应复用同一实例再次启动。
        - 如需重复执行，请重新构建新的 TaskGraph 与节点对象。

        :param name: 任务图名称
        :param graph_mode: 图执行模式, 可选值为 'serial'（串行）、'thread'（线程）或 'async'（异步），默认 'serial'
        """
        self._set_name(name)
        self.set_graph_mode(graph_mode)
        self.set_ctree(LocalEventClient())

        self._init_state()

    def _init_state(self) -> None:
        """
        初始化任务图运行时状态。
        """
        # 用于保存所有子线程的引用
        self._threads = []

        # 用于保存每个节点的运行信息
        self.node_dict = {}

        # 用于保存图结构的邻接表
        self.order_graph = OrderGraph()
        self._analysis_dirty = True

        # 用于保存观察者
        self.observers = ObserverHub()

        # 用于保存节拍 ticker；运行期由装配层注入时钟
        self._tickers = TickHub()

    # ==== 建图 ====

    def set_nodes(self, nodes: list[AnyTaskNode]) -> None:
        """
        添加节点到任务图中

        :param nodes: 待添加的节点列表
        :raises DuplicateNodeError: 存在重复的节点名称
        """
        for node in nodes:
            node_name = node.get_name()
            if node_name in self.node_dict:
                raise DuplicateNodeError(f"duplicate node name: {node_name}")
            self.node_dict[node_name] = node
            self.order_graph.add_node(node_name)

            node.set_ctree(self.ctree_client)

        self._analysis_dirty = True

    def connect(
        self,
        from_nodes: list[AnyTaskNode],
        to_nodes: list[AnyTaskNode],
    ) -> None:
        """
        建立超边连接：`from_nodes` 中的每个节点连接到 `to_nodes` 中的每个节点。

        :param from_nodes: 上游节点列表
        :param to_nodes: 下游节点列表
        """
        for from_node in from_nodes:
            from_name = from_node.get_name()
            if from_name not in self.node_dict:
                raise NodeNotFoundError(f"from node not found: {from_name}")

            for to_node in to_nodes:
                to_name = to_node.get_name()
                if to_name not in self.node_dict:
                    raise NodeNotFoundError(f"to node not found: {to_name}")

                from_node.connect_to(to_node)
                self.order_graph.add_edge(from_name, to_name)

        self._analysis_dirty = True

    # ==== 配置 ====

    def _set_name(self, name: str) -> None:
        """
        设置任务图名称。

        :param name: 任务图名称
        """
        self.name = name

    def set_graph_mode(self, graph_mode: str) -> None:
        """
        设置图执行模式。

        :param graph_mode: 图执行模式, 可选值为 'serial'（串行）或 'thread'（线程）或 'async'（异步）
        :raises InvalidOptionError: graph_mode 不是 'serial' 或 'thread' 或 'async'
        """
        valid_modes = ("serial", "thread", "async")
        if graph_mode not in valid_modes:
            raise InvalidOptionError("graph mode", graph_mode, valid_modes)
        self.graph_mode = graph_mode
        self._analysis_dirty = True

    def set_node_execution_mode(self, execution_mode: str) -> None:
        """
        设置任务链的执行模式

        :param execution_mode: 节点内部执行模式, 可选值为 'serial', 'thread' 或 'async'
        """
        for node in self.node_dict.values():
            node.set_execution_mode(execution_mode)
        self._analysis_dirty = True

    def set_ctree(self, ctree_client: EventClient) -> None:
        """
        设置任务图共享的事件客户端。

        :param ctree_client: 事件客户端实例
        """
        self.ctree_client = ctree_client
        if not hasattr(self, "node_dict"):
            return
        for node in self.node_dict.values():
            node.set_ctree(ctree_client)

    # ==== 观察者 ====

    def add_observer(self, observer: Observer) -> None:
        """
        注册图级观察者。

        图级观察者会收到图中所有节点的事件；该注册仅在 :meth:`run` /
        :meth:`run_async` 路径下生效（这两个入口会把图级 hub 注入每个节点）。

        :param observer: 要注册的观察者实例
        """
        self.observers.add_observer(observer)

    def _inject_observers(self) -> None:
        """
        将图级观察者 hub 注入每个节点。

        注入的是 hub 对象本身，因此运行期往图级 hub 增删观察者会立即对所有节点生效。
        必须在灌入初始任务之前调用，否则初始任务的输入事件不会分发给图级观察者。
        """
        for node in self.node_dict.values():
            node.observers.add_observer(self.observers)

    # ==== 节拍 ====

    def add_ticker(self, ticker: Ticker) -> None:
        """
        注册图级 ticker。

        图级 ticker 会收到整个图运行期间的节拍；该 hub 还会在 :meth:`run` /
        :meth:`run_async` 中收纳每个节点自身的 hub，因此图级 :meth:`get_tickers`
        可以递归找到节点级 ticker。

        :param ticker: 要注册的 ticker 实例
        """
        self._tickers.add_ticker(ticker)

    def get_tickers(self) -> TickHub:
        """
        获取图级节拍 hub。

        运行期该 hub 包含图级 ticker 与每个节点的 hub，可用 ``find`` 递归查找。

        :return: 图级节拍 hub
        """
        return self._tickers

    def inject_tickers(self) -> None:
        """
        将每个节点的节拍 hub 收进图级 hub。

        注入的是 hub 对象本身，因此运行期往节点 hub 增删 ticker 会立即被图级时钟
        覆盖。重复调用是幂等的：已注册的节点 hub 不会被再次加入，避免同一拍被
        重复分发。
        """
        for node in self.node_dict.values():
            if node.tickers not in self._tickers:
                self._tickers.add_ticker(node.tickers)

    # ==== 分析图 ====

    def _build_analysis(self) -> None:
        """
        分析任务图，计算源节点、是否为 DAG 与层级信息。

        :raises ConfigurationError: serial 模式下图含环（非 DAG）时触发
        :return: ``None``。
        """
        if self._analysis_dirty is False:
            return

        self._source_names = source_nodes(self.order_graph)
        self._is_dag = is_dag(self.order_graph)
        node_level_dict = compute_node_levels(self.order_graph)
        self._layers_dict = cluster_by_value_sorted(node_level_dict)
        self._analysis_dirty = False

        if not self._is_dag and self.graph_mode == "serial":
            raise ConfigurationError(
                "TaskGraph contains a cycle while graph_mode='serial'; "
                "serial startup may block or leave tasks unconsumed. "
                "Consider using graph_mode='thread' or 'async'."
            )

    # ==== 执行 ====

    def _run_resources(
        self,
        log_level: str,
        interval: float,
        report: ReportConfig | None,
    ) -> AbstractContextManager[None]:
        """
        按是否持有上报配置选择运行期资源入口。

        ``report is None`` 时装配本地资源；否则装配带上报的资源，并以图自身
        作为远程任务注入目标。两个入口都会一并启动图级节拍 hub 与时钟，并把
        上报 ticker 注册进该 hub。

        :param log_level: :class:`LogObserver` 的日志过滤级别
        :param report: 远程上报配置；``None`` 表示不上报
        :return: 可直接用于 ``with`` 的运行期资源上下文
        """
        if report is None:
            return run_local_resources(
                self.observers,
                self._tickers,
                log_level=log_level,
                interval=interval,
            )
        return run_reporting_resources(
            self.observers,
            self._tickers,
            self,
            log_level=log_level,
            interval=interval,
            report=report,
        )

    def run(
        self,
        init_tasks_dict: Mapping[str, Iterable[Any]],
        *,
        if_put_signal: bool = True,
        log_level: str = DEFAULT_LOG_LEVEL,
        interval: float = DEFAULT_TICK_INTERVAL,
        report: ReportConfig | None = None,
    ) -> None:
        """
        运行任务链，注入初始任务并启动执行。

        本方法负责实例化运行期资源：注入图级观察者，并按 ``report`` 选择是否
        装配上报通道；注入任务后交由 :meth:`start` 处理，最后统一收尾。

        :param init_tasks_dict: 节点名到任务序列的映射；未知节点名会被拒绝
        :param if_put_signal: 是否注入终止信号，默认 True
        :param log_level: 日志过滤级别，默认 ``DEFAULT_LOG_LEVEL``
        :param report: 远程上报配置；``None`` 表示不上报，默认 ``None``
        :return: ``None``
        :raises InvalidOptionError: ``log_level`` 不在允许的级别集合中时
        :raises ExceptionGroup: 注入或执行期间出错；其中可能包含节点名未知的
            :class:`UnknownNodeError`
        """
        self._build_analysis()
        self._inject_observers()
        self.inject_tickers()

        error_list: list[Exception] = []

        try:
            with self._run_resources(log_level, interval, report):
                self.inject_tasks(init_tasks_dict)
                if if_put_signal:
                    self.inject_terminations(self._source_names)
                self.start()
        except Exception as exception:
            error_list.append(exception)

        if error_list:
            raise ExceptionGroup("Errors occurred during run", error_list)

    async def run_async(
        self,
        init_tasks_dict: Mapping[str, Iterable[Any]],
        *,
        if_put_signal: bool = True,
        log_level: str = DEFAULT_LOG_LEVEL,
        interval: float = DEFAULT_TICK_INTERVAL,
        report: ReportConfig | None = None,
    ) -> None:
        """
        运行任务链，注入初始任务并启动执行。

        运行期资源的实例化与收尾同 :meth:`run`，区别仅在于以协程方式启动。

        :param init_tasks_dict: 节点名到任务序列的映射；未知节点名会被拒绝
        :param if_put_signal: 是否注入终止信号，默认 True
        :param log_level: 日志过滤级别，默认 ``DEFAULT_LOG_LEVEL``
        :param report: 远程上报配置；``None`` 表示不上报，默认 ``None``
        :return: ``None``
        :raises InvalidOptionError: ``log_level`` 不在允许的级别集合中时
        :raises ExceptionGroup: 注入或执行期间出错；其中可能包含节点名未知的
            :class:`UnknownNodeError`
        """
        self._build_analysis()
        self._inject_observers()
        self.inject_tickers()

        error_list: list[Exception] = []

        try:
            with self._run_resources(log_level, interval, report):
                self.inject_tasks(init_tasks_dict)
                if if_put_signal:
                    self.inject_terminations(self._source_names)
                await self.start_async()
        except Exception as exception:
            error_list.append(exception)

        if error_list:
            raise ExceptionGroup("Errors occurred during run", error_list)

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
        :param if_put_signal: 是否在恢复任务注入后，为所有源节点补发终止信号，
            默认 ``True``
        :param log_level: 日志过滤级别，默认 ``DEFAULT_LOG_LEVEL``
        :param report: 远程上报配置；``None`` 表示不上报，默认 ``None``
        """
        statuses = ["failed", "pending"] if statuses is None else statuses
        grouped_records = load_tasks_grouped_by_node(db_path, statuses)
        tasks: dict[str, Iterable[Any]] = {}

        for name, records in grouped_records.items():
            if name not in self.node_dict:
                continue
            node = self.node_dict[name]
            if filter_by_error_type:
                retry_error_type_names = node.get_retry_error_type_names()
                records = [
                    record
                    for record in records
                    if str(record["error_type"]) in retry_error_type_names
                    or record["status"] == "pending"
                ]
            tasks[name] = [record["task_json"] for record in records]

        self.run(
            tasks,
            if_put_signal=if_put_signal,
            log_level=log_level,
            interval=interval,
            report=report,
        )

    # ==== 启动 ====

    def prepare_start(self) -> None:
        """
        启动前准备：图分析、必要警告与运行时资源启动。

        本方法会创建线程与文件句柄等运行时资源，调用方应保证在 finally 中
        执行 :meth:`finish_start` 完成收尾。

        :return: ``None``
        """
        self.observers.on_event(
            GraphStartEvent(
                graph=self.name,
                graph_mode=self.graph_mode,
                start_time=time.time(),
                is_dag=self.is_dag(),
                nodes=self.get_nodes(),
                edges=self.get_edges(),
                source_nodes=self.get_source_nodes(),
                node_meta=self.get_node_meta(),
            )
        )

    def finish_start(self, start_perf: float) -> list[Exception]:
        """
        启动后收尾：回收图内状态并记录结束日志。

        ``lifecycle`` / ``log`` 与上报相关 spout、节拍器的启停由外层
        :meth:`run` / :meth:`run_async` 统一管理，本方法只负责图对象自身的收尾逻辑。

        :param start_perf: 启动时刻的 ``perf_counter`` 时间戳，用于计算运行耗时
        :return: 收集到的收尾阶段异常列表
        """
        error_list: list[Exception] = []

        try:
            # 收集并持久化每个节点中未消费的任务
            for node in self.node_dict.values():
                node.drain_task_queue()
        except Exception as exception:
            error_list.append(exception)

        try:
            self.observers.on_event(
                GraphEndEvent(
                    graph=self.name,
                    end_time=time.time(),
                    elapsed=time.perf_counter() - start_perf,
                )
            )
        except Exception as exception:
            error_list.append(exception)

        self._threads.clear()  # 清理已 join 的线程引用

        return error_list

    def start(self) -> None:
        """
        启动任务链。

        根据 :attr:`graph_mode` 选择串行或线程方式启动所有节点。

        提示：
        - 本方法为同步启动入口。
        - 若当前线程已运行事件循环，且图中包含 ``execution_mode='async'`` 的节点，
          同步路径仍会通过 ``asyncio.run`` 启动该节点，可能触发 ``asyncio.run`` 的
          嵌套限制；此时更适合使用 :meth:`start_async` 或 :meth:`run_async`。
        - 图级观察者（:meth:`add_observer`）仅在 :meth:`run` / :meth:`run_async`
          路径下注入；直接调用本方法时图级观察者不会生效。

        :note:
            ``start()`` 为一次性调用；构建期方法在启动前可多次调用。
        """
        start_perf = time.perf_counter()
        error_list: list[Exception] = []

        try:
            self.prepare_start()

            if self.graph_mode == "serial":
                self._execute_nodes_serial()
            elif self.graph_mode == "thread":
                self._execute_nodes_thread()
            else:
                raise InvalidOptionError(
                    "graph mode", self.graph_mode, ("serial", "thread")
                )
        except Exception as exception:
            error_list.append(exception)
        finally:
            finish_errors = self.finish_start(start_perf)
            error_list.extend(finish_errors)

        if error_list:
            raise ExceptionGroup("Errors occurred during graph execution", error_list)

    async def start_async(self) -> None:
        """
        以异步方式启动任务图，适合在已运行事件循环的上下文中调用。

        与同步 :meth:`start` 的区别：
        - async 执行模式的节点通过 :meth:`TaskExecutor.start_async` 以协程方式运行，
          本路径不会在节点内部再调用 ``asyncio.run``，避免嵌套事件循环导致的崩溃；
          同步 :meth:`start` 路径则会为 ``async`` 节点调用 ``asyncio.run``，参见对应文档。
        - serial / thread 执行模式的节点通过 ``asyncio.to_thread`` 在独立线程中运行，
          避免阻塞事件循环。
        :note:
            ``start_async()`` 为一次性调用；构建期方法在启动前可多次调用。
        """
        if self.graph_mode != "async":
            raise InvalidOptionError("graph mode", self.graph_mode, ("async",))

        start_perf = time.perf_counter()
        error_list: list[Exception] = []

        try:
            self.prepare_start()
            await self._execute_nodes_async()
        except Exception as exception:
            error_list.append(exception)
        finally:
            finish_errors = self.finish_start(start_perf)
            error_list.extend(finish_errors)

        if error_list:
            raise ExceptionGroup("Errors occurred during graph execution", error_list)

    def _execute_nodes_serial(self) -> None:
        """
        以串行方式按层展开的拓扑序执行所有节点。

        层间按层级升序、层内按注册顺序逐个执行，每个节点执行完毕后才
        启动下一个。层展开序保证每个节点的所有上游都先于它启动，因此
        执行顺序不再依赖节点注册顺序。
        """
        for node_name_list in self._layers_dict.values():
            for node_name in node_name_list:
                node = self.node_dict[node_name]
                self._execute_node(node)

    def _execute_nodes_thread(self) -> None:
        """
        以线程方式并发执行所有节点。

        每个节点在独立线程中启动，最后统一等待所有线程结束。
        """
        for node in self.node_dict.values():
            t = threading.Thread(
                target=self._execute_node,
                args=(node,),
                name=node.get_name(),
                daemon=True,
            )
            t.start()
            self._threads.append(t)

        for t in self._threads:
            t.join()

    async def _execute_nodes_async(self) -> None:
        """
        异步执行所有节点：全图并发执行。
        """
        tasks = [
            asyncio.create_task(self._execute_node_async(node))
            for node in self.node_dict.values()
        ]
        await asyncio.gather(*tasks)

    def _execute_node(self, node: AnyTaskNode) -> None:
        """
        在同步图启动路径下执行单个节点。

        :param node: 节点
        """
        if node.execution_mode == "async":
            asyncio.run(node.start_async())
        else:
            node.start()

    async def _execute_node_async(self, node: AnyTaskNode) -> None:
        """
        异步执行单个节点：async 模式走协程，其余模式走线程池。

        :param node: 节点
        """
        if node.execution_mode == "async":
            await node.start_async()
        else:
            await asyncio.to_thread(node.start)

    # ==== 查询接口 ====

    def get_nodes(self) -> list[str]:
        """
        获取所有任务节点的名称列表

        :return: 任务节点名称列表
        """
        return self.order_graph.nodes

    def get_edges(self) -> dict[str, list[str]]:
        """
        获取任务图的边邻接表。

        :return: 边信息邻接表 ``{node_name: [next_node_name, ...]}``；
            与底层图结构共享引用，调用方应只读
        """
        return self.order_graph.out_edges

    def get_node_meta(self) -> dict[str, dict[str, Any]]:
        """
        获取各节点的构建期元信息。

        这些字段在运行期固定不变，随图结构一次性上报，不进每轮状态推送。

        :return: ``{node_name: {"class_name": ..., "execution_mode": ..., "max_workers": ...}}``
        """
        return {
            node_name: node.get_meta() for node_name, node in self.node_dict.items()
        }

    def get_source_nodes(self) -> list[str]:
        """
        获取源节点列表

        :return: 源节点列表
        """
        self._build_analysis()
        return self._source_names

    def is_dag(self) -> bool:
        """
        判断任务图是否为有向无环图（DAG）。

        与 :meth:`get_source_nodes` 一致，返回前按需重建图分析缓存。

        :return: 若图为 DAG 则返回 ``True``，否则返回 ``False``
        :rtype: bool
        """
        self._build_analysis()
        return self._is_dag

    def get_layers(self) -> dict[int, list[str]]:
        """
        获取按层级分组的节点名称映射。

        与 :meth:`get_source_nodes` 一致，返回前按需重建图分析缓存。

        :return: ``{层级: 节点名称列表}`` 映射
        :rtype: dict[int, list[str]]
        """
        self._build_analysis()
        return self._layers_dict

    def get_order_graph(self) -> OrderGraph:
        """
        获取任务图对应的有序有向图视图。

        :return: :class:`OrderGraph` 实例
        """
        return self.order_graph

    def get_observers(self) -> ObserverHub:
        """
        获取图级观察者 hub。

        供节点以外的协作者以观察者形式发布事件。

        :return: 图级观察者 hub
        """
        return self.observers

    def get_metrics(self) -> MetricsView | None:
        """
        获取图级指标只读视图。

        图开始运行后，装配层会在图级 hub 注册指标观察者并汇总所有节点的事件；
        运行期间与运行结束后都可读取，尚未开始运行时返回 ``None``。

        :return: 指标只读视图；尚未开始运行时为 ``None``
        """
        return self.observers.find(MetricsObserver)

    # ==== 注入接口 ====

    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None:
        """
        按节点名将注入任务写入待执行队列。

        先为图中存在的节点尽力注入，再对未知节点统一报错，因此单个未知节点
        不会导致其余节点的任务被丢弃。

        :param tasks: 节点名到任务可迭代对象的映射，每个值只会被遍历一次
        :raises UnknownNodeError: 存在图中不存在的目标节点
        """
        missing_nodes: list[str] = []
        for target_node, task_datas in tasks.items():
            if target_node not in self.node_dict:
                missing_nodes.append(target_node)
                continue
            node = self.node_dict[target_node]
            for task in task_datas:
                node.put_task(task)

        if missing_nodes:
            raise UnknownNodeError(
                f"unknown target node(s) for task injection: {missing_nodes}"
            )

    def inject_terminations(self, nodes: Sequence[str]) -> None:
        """
        向指定节点注入终止信号。

        先为图中存在的节点尽力注入，再对未知节点统一报错，因此单个未知节点
        不会导致其余节点的终止信号被丢弃。

        :param nodes: 待注入终止符的节点名序列
        :raises UnknownNodeError: 存在图中不存在的目标节点
        """
        missing_nodes: list[str] = []
        for target_node in nodes:
            if target_node not in self.node_dict:
                missing_nodes.append(target_node)
                continue
            self.node_dict[target_node].put_signal()

        if missing_nodes:
            raise UnknownNodeError(
                f"unknown target node(s) for termination injection: {missing_nodes}"
            )
