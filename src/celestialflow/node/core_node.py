# node/core_node.py
from __future__ import annotations

import inspect
import os
import time
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any, cast

from ..assembly import run_local_resources
from ..observer import (
    MetricsObserver,
    NodeEndEvent,
    NodeStartEvent,
    Observer,
    ObserverHub,
    TaskFailEvent,
    TaskInputEvent,
    TaskRetryEvent,
    TaskSkipEvent,
    TaskStartEvent,
    TerminationInputEvent,
)
from ..persist import LifecycleObserver
from ..persist.util_sqlite import (
    load_task_error_records,
    load_task_result_records,
    load_tasks_grouped_by_node,
)
from ..runtime import (
    TaskEnvelope,
    TaskInQueue,
    TaskOutQueue,
)
from ..runtime.util_errors import (
    ConfigurationError,
    InvalidOptionError,
    PersistedError,
    UnconsumedError,
)
from ..runtime.util_event import EventClient, LocalEventClient
from ..runtime.util_format import format_repr
from ..runtime.util_log_level import DEFAULT_LOG_LEVEL
from ..runtime.util_types import (
    CTreeEvent,
    MetricsView,
    TerminationSignal,
)
from ..ticker import DEFAULT_TICK_INTERVAL, Ticker, TickHub
from .core_dispatch import TaskDispatch
from .util_callable import validate_executor_func_signature


class BaseTaskNode[T, R, Y]:
    """任务节点基类，支持串行、线程和异步三种执行模式。

    注意：
    - ``start()`` / ``start_async()`` 为一次性调用；启动并运行完成后，不保证当前实例可被
      安全重置并再次复用。如需重复执行同一逻辑，请重新创建新的 BaseTaskNode 实例。
    - 启动前的 setter（``set_execution_mode`` / ``set_retry_exceptions`` / ``set_ctree`` /
      ``add_observer`` 等）允许在 start 之前多次调用。
    - 任务输入/结果队列与 ctree 客户端由节点自身持有；指标观察者与全局
      ``LifecycleObserver`` / ``LogObserver`` 的装配与启停，独立运行时由
      :func:`~celestialflow.assembly.run_local_resources` 统一负责，参与图调度时
      由图级观察者统一维护。BaseTaskNode 自身不直接持有持久化观察者实例。
    - 节点持有自己的节拍 hub（:attr:`tickers`）：独立运行时由
      :func:`~celestialflow.assembly.run_local_resources` 连同时钟一起启动；参与图
      调度时该 hub 会被图级 hub 收纳，随图级时钟一同驱动。
    """

    # ==== 类级类型注解 ====

    _name: str
    task_queue: TaskInQueue[T]
    yield_queue: TaskOutQueue[Y]
    max_workers: int
    max_retries: int
    retry_exceptions: tuple[type[Exception], ...]
    max_info: int
    _dispatch: TaskDispatch[T, R, Y]
    execution_mode: str
    func: Callable[[T], R] | Callable[[T], Awaitable[R]]
    skip_func: Callable[[T], bool] | None
    delay_func: Callable[[int], float] | None
    ctree_client: EventClient
    observers: ObserverHub
    tickers: TickHub

    # ==== 初始化 ====

    def __init__(
        self,
        name: str,
        func: Callable[[T], R] | Callable[[T], Awaitable[R]],
        *,
        execution_mode: str = "serial",
        max_workers: int | None = None,
        max_retries: int = 1,
        max_queue_size: int = 0,
        max_info: int = 50,
        skip_func: Callable[[T], bool] | None = None,
        delay_func: Callable[[int], float] | None = None,
    ):
        """
        初始化 BaseTaskNode

        :param name: 节点/管理器名称
        :param func: 可调用对象
        :param execution_mode: 执行模式，可选 'serial', 'thread', 'async'，默认 'serial'
        :param max_workers: 同时处理数量，默认根据 CPU 核心数动态调整
        :param max_retries: 任务的最大重试次数, 默认值为 1，表示每个任务最多执行两次（一次正常执行 + 一次重试）
        :param max_queue_size: 任务输入队列的最大容量，默认为 0，表示无限制
        :param max_info: 日志中每条信息的最大长度，默认 50
        :param skip_func: 任务跳过判定函数，接受单个任务参数并返回 ``bool``；
            返回 ``True`` 时该任务不执行 ``func`` 而直接记为跳过，默认 ``None`` 表示不跳过任何任务
        :param delay_func: 重试延迟函数，接受当前失败次数 ``fail_times`` 并返回重试前的等待秒数；
            默认 ``None`` 表示不等待
        :note:
            ``start()`` / ``start_async()`` 为一次性调用；启动前的 setter 与 observer
            注册允许重复调用。
        """

        self.set_name(name)
        self._set_func(func)
        self.set_skip_func(skip_func)
        self.set_delay_func(delay_func)

        self.set_execution_mode(execution_mode)
        self.max_workers = max_workers or min(32, (os.cpu_count() or 1) + 4)
        self.max_retries = max(max_retries, 0)
        self.retry_exceptions = ()
        self.max_queue_size = max_queue_size
        self.max_info = max_info

        self.set_ctree(LocalEventClient())

        # IDE 类型检查器会把这里的 ``self`` 视为更宽的 ``Self``，
        # 显式收窄为 ``BaseTaskNode[T, R, Y]`` 可避免初始化阶段的误报。
        self._dispatch = TaskDispatch(
            cast(BaseTaskNode[T, R, Y], self), self.func, self.max_workers
        )
        self.task_queue = TaskInQueue(
            out_name=self.get_name(),
            maxsize=self.max_queue_size,
        )
        self.yield_queue = TaskOutQueue(
            in_name=self.get_name(),
        )
        self.observers = ObserverHub()
        self.tickers = TickHub()

    # ==== 观察者 ====
    def add_observer(self, observer: Observer) -> None:
        """
        注册观察者。

        :param observer: 要注册的观察者实例
        """
        self.observers.add_observer(observer)

    # ==== 节拍 ====
    def add_ticker(self, ticker: Ticker) -> None:
        """
        注册节点级 ticker。

        独立运行时由节点自己的时钟驱动；参与图调度时随图级时钟一同驱动。

        :param ticker: 要注册的 ticker 实例
        """
        self.tickers.add_ticker(ticker)

    def get_tickers(self) -> TickHub:
        """
        获取节点自身的节拍 hub。

        :return: 节点节拍 hub
        """
        return self.tickers

    # ==== 配置 ====

    def _set_func(
        self,
        func: Callable[[T], R] | Callable[[T], Awaitable[R]],
    ) -> None:
        """
        设置执行函数

        :param func: 执行函数
        """
        parameter_count = validate_executor_func_signature(func)
        if parameter_count != 1:
            raise ConfigurationError(
                f"BaseTaskNode func '{getattr(func, '__name__', type(func).__name__)}' "
                "must accept exactly one positional task argument."
            )

        self.func = func

    def set_skip_func(self, skip_func: Callable[[T], bool] | None) -> None:
        """
        设置任务跳过判定函数。

        :param skip_func: 接受单个任务参数并返回 ``bool`` 的判定函数；
            ``True`` 表示该任务应被跳过；``None`` 表示不跳过任何任务
        :raises ConfigurationError: 判定函数未接受恰好一个位置参数
        :raises CallableParameterKindError: 判定函数包含 VAR/KEYWORD 参数
        """
        if skip_func is None:
            self.skip_func = None
            return

        parameter_count = validate_executor_func_signature(skip_func)
        if parameter_count != 1:
            raise ConfigurationError(
                f"BaseTaskNode skip_func '{getattr(skip_func, '__name__', type(skip_func).__name__)}' "
                "must accept exactly one positional task argument."
            )

        self.skip_func = skip_func

    def set_delay_func(self, delay_func: Callable[[int], float] | None) -> None:
        """
        设置重试延迟函数。

        :param delay_func: 接受当前失败次数 ``fail_times`` 并返回重试前等待秒数的函数；
            ``None`` 表示不等待
        :raises ConfigurationError: 延迟函数未接受恰好一个位置参数
        :raises CallableParameterKindError: 延迟函数包含 VAR/KEYWORD 参数
        """
        if delay_func is None:
            self.delay_func = None
            return

        parameter_count = validate_executor_func_signature(delay_func)
        if parameter_count != 1:
            raise ConfigurationError(
                f"BaseTaskNode delay_func '{getattr(delay_func, '__name__', type(delay_func).__name__)}' "
                "must accept exactly one positional fail_times argument."
            )

        self.delay_func = delay_func

    def set_execution_mode(self, execution_mode: str) -> None:
        """
        设置执行模式

        :param execution_mode: 执行模式，可以是 'thread'（线程）, 'async'（异步）, 'serial'（串行）
        :raises InvalidOptionError: execution_mode 不是合法值
        :raises ConfigurationError: 异步模式下 func 不是协程函数
        """
        valid_modes = ("serial", "thread", "async")
        if execution_mode not in valid_modes:
            raise InvalidOptionError("execution mode", execution_mode, valid_modes)
        self.execution_mode = execution_mode

        if execution_mode == "async" and not inspect.iscoroutinefunction(self.func):
            raise ConfigurationError(
                f"execution_mode is 'async' but '{self.func.__name__}' is not a coroutine function"
            )

    def set_ctree(self, ctree_client: EventClient) -> None:
        """
        设置节点使用的事件客户端。

        :param ctree_client: 事件客户端实例
        """
        self.ctree_client = ctree_client

    def set_name(self, name: str) -> None:
        """
        设置节点/管理器名称。

        :param name: 节点/管理器名称
        """
        self._name = name

    def set_retry_exceptions(self, *exceptions: type[Exception]) -> None:
        """
        添加需要重试的异常类型

        :param exceptions: 异常类型
        """
        self.retry_exceptions = self.retry_exceptions + tuple(exceptions)

    def get_retry_error_type_names(self) -> set[str]:
        """
        获取当前节点允许从持久化失败记录中恢复的错误类型名称集合。

        :return: 可重试错误类型名称集合
        :rtype: set[str]
        """
        return {exception_type.__name__ for exception_type in self.retry_exceptions}

    # ==== 查询 ====

    def get_name(self) -> str:
        """
        获取当前节点/管理器名称

        :return: 当前节点/管理器名称
        """
        return self._name

    def get_metrics(self) -> MetricsView | None:
        """
        获取当前指标只读视图。

        独立运行时返回节点自身的指标视图；参与图调度时，指标观察者注册在图级
        hub 上且图级 hub 已注入本节点，因此返回图级视图，可用节点名读取图中各
        节点的指标。运行开始后可用，包括运行期间的实时查询；尚未开始运行时
        返回 ``None``。

        :return: 指标只读视图；尚未开始运行时为 ``None``
        """
        return self.observers.find(MetricsObserver)

    def _get_class_name(self) -> str:
        """
        获取当前节点类名

        :return: 当前节点类名
        """
        return self.__class__.__name__

    def get_meta(self) -> dict[str, Any]:
        """
        获取节点的构建期元信息。

        这些字段在运行期固定不变，随图结构一次性上报

        :return: 包含 ``class_name``、``execution_mode`` 与 ``max_workers`` 的字典
        """
        return {
            "class_name": self._get_class_name(),
            "execution_mode": self.execution_mode,
            "max_workers": self.max_workers,
        }

    # ==== 绑定 ====

    def connect_to(self, next_node: BaseTaskNode[Any, Any, Any]) -> None:
        """
        绑定下游节点，将当前节点注册为其前置节点。

        绑定只建立节点与队列之间的数据通路；上下游传输计数由指标观察者在投递
        事件（``TaskInputEvent``）中推导，不再在节点间共享计数器对象。

        :param next_node: 下游节点
        """
        self.yield_queue.add_queue(next_node.get_name(), next_node.task_queue)
        next_node.task_queue.add_source_name(self.get_name())

    # ==== 任务队列 ====

    def put_task(self, task: T) -> None:
        """
        将单个任务封装为 TaskEnvelope 并放入队列。

        :param task: 原始任务数据
        """
        input_id = self.ctree_client.emit(
            CTreeEvent.TASK_INPUT,
        )
        envelope: TaskEnvelope[T] = TaskEnvelope(task, input_id)
        self.task_queue.put(envelope)

        task_repr = self.get_repr(task)
        self.observers.on_event(
            TaskInputEvent(
                node=self.get_name(),
                task=task,
                task_repr=task_repr,
                input_id=input_id,
                parent_ids=(),
                from_node="",
                timestamp=time.time(),
            )
        )

    def put_signal(self) -> None:
        """
        放入终止信号到队列。
        """
        termination_id = self.ctree_client.emit(
            CTreeEvent.TERMINATION_INPUT,
        )
        signal = TerminationSignal(termination_id, source="input")
        self.task_queue.put(signal)
        self.observers.on_event(
            TerminationInputEvent(
                node=self.get_name(),
                termination_id=termination_id,
                timestamp=time.time(),
            )
        )

    def drain_task_queue(self) -> None:
        """清空任务队列，将所有任务移至失败队列。"""
        remaining_sources = self.task_queue.drain()

        # 持久化逻辑
        for source in remaining_sources:
            self.handle_task_fail(source, UnconsumedError())

    def get_repr(self, task: T | R | Y) -> str:
        """
        获取任务/结果对象的可读字符串表示

        :param task: 任务对象
        :return: 任务信息字符串
        """
        return f"({format_repr(task, self.max_info)})"

    # ==== 结果处理 ====

    def process_task_success(
        self, task_envelope: TaskEnvelope[T], result: R, start_perf: float
    ) -> None:
        """
        统一处理成功任务

        :param task_envelope: 完成的任务
        :param result: 任务的结果
        :param start_perf: 任务开始时间
        """
        raise NotImplementedError

    def handle_task_start(self, task_envelope: TaskEnvelope[T]) -> None:
        """
        记录任务开始执行：广播开始事件。

        每个任务在真正开始执行时只广播一次；被跳过的任务不广播，重试也不会重复广播。
        调用方需在跳过判定之后、进入执行/重试循环之前调用。

        :param task_envelope: 开始执行的任务
        """
        task = task_envelope.get_task()
        task_id = task_envelope.get_id()

        self.observers.on_event(
            TaskStartEvent(
                node=self.get_name(),
                task=task,
                task_repr=self.get_repr(task),
                task_id=task_id,
                timestamp=time.time(),
            )
        )

    def handle_task_fail(
        self,
        task_envelope: TaskEnvelope[T],
        exception: Exception,
    ) -> None:
        """
        记录失败任务并持久化错误信息。

        :param task_envelope: 失败的任务
        :param exception: 捕获的异常
        """
        task = task_envelope.get_task()
        task_id = task_envelope.get_id()

        error_id = self.ctree_client.emit(
            CTreeEvent.TASK_ERROR,
            parents=[task_id],
        )

        task_repr = self.get_repr(task)
        self.observers.on_event(
            TaskFailEvent(
                node=self.get_name(),
                task=task,
                task_repr=task_repr,
                exception=exception,
                task_id=task_id,
                error_id=error_id,
                timestamp=time.time(),
            )
        )

    def handle_task_skip(self, task_envelope: TaskEnvelope[T]) -> None:
        """
        记录被跳过的任务：发布跳过事件并持久化跳过信息。

        :param task_envelope: 被跳过的任务
        """
        task = task_envelope.get_task()
        task_id = task_envelope.get_id()

        skip_id = self.ctree_client.emit(
            CTreeEvent.TASK_SKIP,
            parents=[task_id],
        )

        task_repr = self.get_repr(task)
        self.observers.on_event(
            TaskSkipEvent(
                node=self.get_name(),
                task=task,
                task_repr=task_repr,
                task_id=task_id,
                skip_id=skip_id,
                timestamp=time.time(),
            )
        )

    def log_task_retry(
        self,
        task_envelope: TaskEnvelope[T],
        exception: Exception,
        fail_times: int,
        delay_time: float,
    ) -> None:
        """
        为重试任务生成新的信封 ID 并记录日志

        :param task_envelope: 发生异常的任务
        :param exception: 捕获的异常
        :param fail_times: 当前失败次数
        :param delay_time: 本次重试前的等待秒数
        """
        task = task_envelope.get_task()
        task_id = task_envelope.get_id()
        retry_id = self.ctree_client.emit(
            CTreeEvent.TASK_RETRY,
            parents=[task_id],
        )

        self.observers.on_event(
            TaskRetryEvent(
                node=self.get_name(),
                task=task,
                task_repr=self.get_repr(task),
                exception=exception,
                fail_times=fail_times,
                delay_time=delay_time,
                task_id=task_id,
                retry_id=retry_id,
                timestamp=time.time(),
            )
        )

    # ==== 执行 ====

    def run(
        self,
        task_source: Iterable[T],
        *,
        if_put_signal: bool = True,
        log_level: str = DEFAULT_LOG_LEVEL,
        interval: float = DEFAULT_TICK_INTERVAL,
    ) -> None:
        """
        执行任务。

        本方法通过 :func:`~celestialflow.assembly.run_local_resources` 装配单节点
        运行期资源（指标观察者、全局 funnel 观察者、``lifecycle`` / ``log``
        spout，以及驱动节点 ticker hub 的时钟）；任务注入后交由 :meth:`start`
        处理，最后统一收尾。

        :param task_source: 任务源
        :param if_put_signal: 是否注入终止信号，默认 True
        :param log_level: 日志过滤级别，默认 ``DEFAULT_LOG_LEVEL``
        :param interval: 节拍时钟基准周期（秒），默认 ``DEFAULT_TICK_INTERVAL``
        :return: ``None``
        :raises InvalidOptionError: ``log_level`` 不在允许的级别集合中时
        """
        error_list: list[Exception] = []

        try:
            with run_local_resources(
                self.observers,
                self.tickers,
                log_level=log_level,
                interval=interval,
            ):
                for task in task_source:
                    self.put_task(task)
                if if_put_signal:
                    self.put_signal()
                self.start()
        except Exception as exception:
            error_list.append(exception)

        if error_list:
            raise ExceptionGroup("Errors occurred during run", error_list)

    async def run_async(
        self,
        task_source: Iterable[T],
        *,
        if_put_signal: bool = True,
        log_level: str = DEFAULT_LOG_LEVEL,
        interval: float = DEFAULT_TICK_INTERVAL,
    ) -> None:
        """
        异步启动任务节点。

        运行期资源的实例化与收尾同 :meth:`run`，区别仅在于以协程方式启动。

        :param task_source: 任务源
        :param if_put_signal: 是否注入终止信号，默认 True
        :param log_level: 日志过滤级别，默认 ``DEFAULT_LOG_LEVEL``
        :param interval: 节拍时钟基准周期（秒），默认 ``DEFAULT_TICK_INTERVAL``
        :return: ``None``
        :raises InvalidOptionError: ``log_level`` 不在允许的级别集合中时
        """
        error_list: list[Exception] = []

        try:
            with run_local_resources(
                self.observers,
                self.tickers,
                log_level=log_level,
                interval=interval,
            ):
                for task in task_source:
                    self.put_task(task)
                if if_put_signal:
                    self.put_signal()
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
        log_level: str = DEFAULT_LOG_LEVEL,
        interval: float = DEFAULT_TICK_INTERVAL,
    ) -> None:
        """
        从 sqlite 持久化库中读取当前节点的任务并启动执行。

        :param db_path: sqlite 数据库文件路径
        :param statuses: 记录状态过滤列表，默认 ``["failed", "pending"]``
        :param filter_by_error_type: 是否按当前执行器的 ``retry_exceptions`` 过滤
            ``error_type``，默认 ``False``
        :param log_level: 日志过滤级别，默认 ``DEFAULT_LOG_LEVEL``
        :param interval: 节拍时钟基准周期（秒），默认 ``DEFAULT_TICK_INTERVAL``
        """
        statuses = ["failed", "pending"] if statuses is None else statuses
        grouped_tasks = load_tasks_grouped_by_node(db_path, statuses)
        records = grouped_tasks.get(self.get_name(), [])

        if filter_by_error_type:
            retry_error_type_names = self.get_retry_error_type_names()
            records = [
                record
                for record in records
                if str(record["error_type"]) in retry_error_type_names
                or record["status"] == "pending"
            ]
        tasks = [cast(T, record["task_json"]) for record in records]

        self.run(tasks, log_level=log_level, interval=interval)

    # ==== 启动 ====

    def prepare_start(self) -> None:
        """
        启动前准备：广播节点启动事件。

        :return: ``None``
        """
        self.observers.on_event(
            NodeStartEvent(
                node=self.get_name(),
                execution_mode=self.execution_mode,
                max_workers=self.max_workers,
                timestamp=time.time(),
            )
        )

    def finish_start(self, start_perf: float) -> list[Exception]:
        """
        启动后清理：广播执行结束事件。

        :param start_perf: 启动时的时间戳
        """
        error_list: list[Exception] = []
        elapsed = time.perf_counter() - start_perf

        try:
            self.observers.on_event(
                NodeEndEvent(
                    node=self.get_name(),
                    execution_mode=self.execution_mode,
                    max_workers=self.max_workers,
                    elapsed=elapsed,
                    timestamp=time.time(),
                )
            )
        except Exception as exception:
            error_list.append(exception)

        return error_list

    def start(self) -> None:
        """
        根据 execution_mode 的值，选择串行或线程方式执行任务。

        async 模式不支持通过本方法启动，请使用 :meth:`start_async`。

        :raises InvalidOptionError: execution_mode 不是 'serial' 或 'thread' 时触发
        :note:
            ``start()`` 为一次性调用；启动前的 setter 与 observer 注册允许重复调用。
        """
        start_perf = time.perf_counter()
        error_list: list[Exception] = []

        try:
            self.prepare_start()

            if self.execution_mode == "thread":
                self._dispatch.dispatch_thread()
            elif self.execution_mode == "serial":
                self._dispatch.dispatch_serial()
            else:
                raise InvalidOptionError(
                    "execution mode", self.execution_mode, ("serial", "thread")
                )
        except Exception as exception:
            error_list.append(exception)
        finally:
            error_list.extend(self.finish_start(start_perf))

        if error_list:
            raise ExceptionGroup("Errors occurred during execution", error_list)

    async def start_async(self) -> None:
        """
        异步地执行任务。

        :raises InvalidOptionError: execution_mode 不是 'async' 时触发
        :note:
            ``start_async()`` 为一次性调用；启动前的 setter 与 observer 注册允许重复调用。
        """
        if self.execution_mode != "async":
            raise InvalidOptionError("execution mode", self.execution_mode, ("async",))

        start_perf = time.perf_counter()
        error_list: list[Exception] = []

        try:
            self.prepare_start()
            await self._dispatch.dispatch_async()
        except Exception as exception:
            error_list.append(exception)
        finally:
            error_list.extend(self.finish_start(start_perf))

        if error_list:
            raise ExceptionGroup("Errors occurred during execution", error_list)

    # ==== 结果获取 ====

    def _find_lifecycle_db_path(self) -> Path | None:
        """
        在当前节点的观察者 hub 中查找 lifecycle 观察者并返回其数据库路径。

        查找会递归进入嵌套 hub，因此既能命中独立运行时直接注册在节点上的
        观察者，也能命中图运行时由节点共享的图级观察者。

        :return: 生命周期数据库路径；未找到观察者或尚未启动时为 ``None``
        """
        lifecycle = self.observers.find(LifecycleObserver)
        if lifecycle is None:
            return None
        return lifecycle.db_path

    def get_success_pairs(self) -> list[tuple[T, R]]:
        """
        获取成功任务的列表。

        通过观察者 hub 查找 :class:`~celestialflow.persist.core_lifecycle.LifecycleObserver`
        并读取其数据库路径，因此独立运行与图级调度均可用。

        :return: (task, result) 元组列表；无 lifecycle 库时为空
        """
        db_path = self._find_lifecycle_db_path()
        if db_path is None:
            return []
        return load_task_result_records(db_path, self.get_name())

    def get_error_pairs(self) -> list[tuple[T, PersistedError]]:
        """
        获取出错任务的列表。

        可用条件同 :meth:`get_success_pairs`，无 lifecycle 库时返回空列表。

        :return: (task, PersistedError) 元组列表；无 lifecycle 库时为空
        """
        db_path = self._find_lifecycle_db_path()
        if db_path is None:
            return []
        task_error_pairs = load_task_error_records(db_path, self.get_name())
        return [
            (task, PersistedError(error_type, error_message))
            for task, (error_type, error_message) in task_error_pairs
        ]
