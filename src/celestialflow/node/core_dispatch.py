# node/core_dispatch.py
from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import (
    FIRST_COMPLETED,
    Future,
    ThreadPoolExecutor,
    wait,
)
from typing import TYPE_CHECKING

from ..observer import TerminationMergeEvent
from ..runtime import TaskEnvelope
from ..runtime.util_errors import ConfigurationError, InitializationError
from ..runtime.util_types import CTreeEvent, TerminationIdPool, TerminationSignal

if TYPE_CHECKING:
    from .core_node import BaseTaskNode


class TaskDispatch[T, R, Y]:
    """任务调度器，负责以串行、线程或异步方式执行单个任务。"""

    # ==== 初始化 ====
    def __init__(
        self,
        task_node: BaseTaskNode[T, R, Y],
        func: Callable[[T], R] | Callable[[T], Awaitable[R]],
        max_workers: int,
    ):
        """
        初始化任务运行器

        :param task_node: 任务节点
        :param func: 任务函数
        :param max_workers: 工作线程数量限制
        """
        self._task_node = task_node
        self._func = func
        self._max_workers = max_workers

        self._pool: ThreadPoolExecutor | None = None

    def _call_sync(self, task: T) -> R:
        """
        调用同步任务函数；若返回 awaitable，说明模式与函数类型不匹配。

        :param task: 任务参数
        :return: 任务执行结果
        :rtype: R
        :raises ConfigurationError: 若任务函数返回 awaitable 但执行模式不是异步
        """
        result = self._func(task)
        if inspect.isawaitable(result):
            raise ConfigurationError(
                "execution_mode is not 'async' but task function returned an awaitable object"
            )
        return result

    async def _call_async(self, task: T) -> R:
        """
        调用异步任务函数；若返回值不可 await，说明模式与函数类型不匹配。

        :param task: 任务参数
        :return: 任务执行结果
        :rtype: R
        :raises ConfigurationError: 若任务函数返回非 awaitable 但执行模式是异步
        """
        result = self._func(task)
        if not inspect.isawaitable(result):
            raise ConfigurationError(
                "execution_mode is 'async' but task function did not return an awaitable object"
            )
        return await result

    def _init_pool(self, execution_mode: str) -> None:
        """
        初始化线程池，根据执行模式和当前是否为空来判断是否初始化

        :param execution_mode: 执行模式，"thread"
        """
        # 可以复用的线程池
        if execution_mode == "thread" and self._pool is None:
            self._pool = ThreadPoolExecutor(max_workers=self._max_workers)

    # ==== 预处理 ====
    def _process_termination_signal(
        self, termination_pool: TerminationIdPool
    ) -> TerminationSignal:
        """
        处理终止信号，生成 merge 事件

        :param termination_pool: 包含多个终止信号 ID 的池
        :return: 合并后的终止信号
        """
        parent_ids = termination_pool.ids
        termination_id: int = self._task_node.ctree_client.emit(
            CTreeEvent.TERMINATION_MERGE,
            parents=parent_ids,
        )
        signal = TerminationSignal(
            termination_id,
            source=self._task_node.get_name(),
        )
        self._task_node.observers.on_event(
            TerminationMergeEvent(
                node=self._task_node.get_name(),
                parent_ids=parent_ids,
                termination_id=termination_id,
                timestamp=time.time(),
            )
        )
        return signal

    # ==== 工作执行 ====
    def _worker(self, task_envelope: TaskEnvelope[T]) -> None:
        """
        同步执行单个任务（跳过判定、计时、成功/失败处理）

        :param task_envelope: 包含任务信息的信封
        """
        try:
            task: T = task_envelope.get_task()

            if self._task_node.skip_func is not None and self._task_node.skip_func(task):
                self._task_node.handle_task_skip(task_envelope)
                return

            self._task_node.handle_task_start(task_envelope)
            max_retries: int = self._task_node.max_retries

            for fail_times in range(1, max_retries + 2):
                try:
                    start_perf = time.perf_counter()
                    result: R = self._call_sync(task)
                    self._task_node.process_task_success(
                        task_envelope, result, start_perf
                    )
                    return
                except Exception as exception:
                    if fail_times > max_retries or not isinstance(
                        exception, self._task_node.retry_exceptions
                    ):
                        # 如果无重试机会或非可试异常, 则直接处理失败
                        self._task_node.handle_task_fail(task_envelope, exception)
                        return

                    # 重试
                    delay_time = 0.0
                    if self._task_node.delay_func is not None:
                        delay_time = self._task_node.delay_func(fail_times)
                    self._task_node.log_task_retry(task_envelope, exception, fail_times, delay_time)
                    if delay_time > 0:
                        time.sleep(delay_time)

        except Exception as exception:
            self._task_node.handle_task_fail(task_envelope, exception)

    async def _async_worker(self, task_envelope: TaskEnvelope[T]) -> None:
        """
        异步执行单个任务（跳过判定、计时、成功/失败处理）

        :param task_envelope: 包含任务信息的信封
        """
        try:
            task: T = task_envelope.get_task()

            if self._task_node.skip_func is not None and self._task_node.skip_func(task):
                self._task_node.handle_task_skip(task_envelope)
                return

            self._task_node.handle_task_start(task_envelope)
            max_retries: int = self._task_node.max_retries

            for fail_times in range(1, max_retries + 2):
                try:
                    start_perf = time.perf_counter()
                    result: R = await self._call_async(task)
                    self._task_node.process_task_success(
                        task_envelope, result, start_perf
                    )
                    return
                except Exception as exception:
                    if fail_times > max_retries or not isinstance(
                        exception, self._task_node.retry_exceptions
                    ):
                        self._task_node.handle_task_fail(task_envelope, exception)
                        return

                    # 重试
                    delay_time = 0.0
                    if self._task_node.delay_func is not None:
                        delay_time = self._task_node.delay_func(fail_times)
                    self._task_node.log_task_retry(task_envelope, exception, fail_times, delay_time)
                    if delay_time > 0:
                        await asyncio.sleep(delay_time)

        except Exception as exception:
            self._task_node.handle_task_fail(task_envelope, exception)

    # ==== 调度 ====
    def dispatch_serial(self) -> None:
        """
        串行地执行任务
        """
        task_queue = self._task_node.task_queue
        yield_queue = self._task_node.yield_queue

        while True:
            envelope = task_queue.get()
            if isinstance(envelope, TerminationIdPool):
                termination_signal = self._process_termination_signal(envelope)
                break

            self._worker(envelope)

        yield_queue.put(termination_signal)

    def dispatch_thread(self) -> None:
        """
        使用指定的线程池来并行执行任务。
        """
        self._init_pool(execution_mode="thread")
        try:
            task_queue = self._task_node.task_queue
            yield_queue = self._task_node.yield_queue

            pending: set[Future[None]] = set()  # 用于存储等待执行的任务

            while True:
                envelope = task_queue.get()
                if isinstance(envelope, TerminationIdPool):
                    termination_signal = self._process_termination_signal(envelope)
                    break

                if self._pool is None:
                    raise InitializationError("execution pool has not been initialized")

                # 等待出现空闲执行槽位
                while len(pending) >= self._max_workers:
                    _done, pending = wait(pending, return_when=FIRST_COMPLETED)

                pending.add(self._pool.submit(self._worker, envelope))

            # 等待当前批次的所有任务完成
            _done, pending = wait(pending)
            yield_queue.put(termination_signal)

        finally:
            # 避免pool未完全释放
            self._release_pool()

    async def dispatch_async(self) -> None:
        """
        异步地执行任务，限制并发数量。
        支持流式到达的任务，边收边跑。
        """
        task_queue = self._task_node.task_queue
        yield_queue = self._task_node.yield_queue

        pending: set[asyncio.Task[None]] = set()

        async def worker(envelope: TaskEnvelope[T]) -> None:
            await self._async_worker(envelope)

        while True:
            envelope = await asyncio.to_thread(task_queue.get)
            if isinstance(envelope, TerminationIdPool):
                termination_signal = self._process_termination_signal(envelope)
                break

            while len(pending) >= self._max_workers:
                _done, pending = await asyncio.wait(
                    pending,
                    return_when=asyncio.FIRST_COMPLETED,
                )

            task = asyncio.create_task(worker(envelope))
            pending.add(task)

        if pending:
            await asyncio.gather(*pending)

        yield_queue.put(termination_signal)

    # ==== 清理 ====
    def _release_pool(self) -> None:
        """
        关闭线程池，释放资源
        """
        if self._pool is None:
            return

        self._pool.shutdown(wait=True)
        self._pool = None
