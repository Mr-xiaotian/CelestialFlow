# observer/core_metrics.py
from __future__ import annotations

from threading import Lock

from ..runtime.util_types import NodeMetrics, NodeStatus
from .core_event import (
    Event,
    NodeEndEvent,
    NodeStartEvent,
    TaskFailEvent,
    TaskInputEvent,
    TaskSkipEvent,
    TaskStartEvent,
    TaskSuccessEvent,
)
from .core_observer import Observer


class MetricsObserver(Observer):
    """图级指标观察者（写模型 + 只读视图）。

    持有任务图中每个节点的计数、状态与运行起始时间，并作为观察者从事件中写入：

    - 节点生命周期：``NodeStartEvent`` / ``NodeEndEvent`` 维护节点状态；
    - 任务事件：``TaskInputEvent`` 区分外部注入与上游投递，``TaskSkipEvent`` 累加
      跳过计数，``TaskStartEvent`` 按 ``task_id`` 登记执行中的任务，
      ``TaskSuccessEvent`` / ``TaskFailEvent`` 结束对应任务的执行中状态并累加对应计数。

    存储格随首个事件按需建立，边计数亦由实际任务流向增量写入，因此不依赖建图期的
    结构事件；上游投递会同时写入接收方的上游计数与来源方的下游计数，无需在节点间
    共享计数器对象，也无需按节点类型特化统计逻辑。

    读取通过 :class:`~celestialflow.runtime.util_types.MetricsView` 协议暴露，
    返回不可变的 :class:`~celestialflow.runtime.util_types.NodeMetrics` 快照。
    单个实例服务一个运行作用域：整张任务图，或独立运行的单节点。
    """

    def __init__(self) -> None:
        """初始化指标观察者及其节点存储格表。"""
        self._lock = Lock()

        self._status: dict[str, NodeStatus] = {}
        self._start_time: dict[str, float] = {}
        self._end_time: dict[str, float] = {}
        self._skip: dict[str, int] = {}
        self._success: dict[str, int] = {}
        self._fail: dict[str, int] = {}
        self._running: dict[str, set[int]] = {}
        self._external: dict[str, int] = {}
        self._upstream: dict[str, dict[str, int]] = {}
        self._downstream: dict[str, dict[str, int]] = {}

    # ==== 内部存储 ====

    def _ensure(self, node: str) -> None:
        """
        按需建立节点存储格（幂等）。调用方需自行持有锁。

        :param node: 节点名称
        """
        # 节点自身情况
        self._status.setdefault(node, NodeStatus.NOT_STARTED)
        self._start_time.setdefault(node, 0.0)
        self._end_time.setdefault(node, 0.0)

        # 任务执行情况
        self._skip.setdefault(node, 0)
        self._success.setdefault(node, 0)
        self._fail.setdefault(node, 0)
        self._running.setdefault(node, set())
        self._external.setdefault(node, 0)
        self._upstream.setdefault(node, {})
        self._downstream.setdefault(node, {})

    def _build(self, node: str) -> NodeMetrics:
        """
        基于当前存储构造节点快照。调用方需自行持有锁。

        :param node: 节点名称
        """
        external_input = self._external[node]
        upstream_counts = self._upstream[node]
        upstream_input = sum(upstream_counts.values())
        input_total = external_input + upstream_input

        skipped = self._skip[node]
        succeeded = self._success[node]
        failed = self._fail[node]
        processed = skipped + succeeded + failed
        running = len(self._running[node])

        return NodeMetrics(
            node=node,
            status=self._status[node],
            start_time=self._start_time[node],
            end_time=self._end_time[node],
            external_input=external_input,
            upstream_input=upstream_input,
            input_total=input_total,
            skipped=skipped,
            succeeded=succeeded,
            failed=failed,
            processed=processed,
            pending=max(0, input_total - processed),
            running=running,
            upstream_counts=dict(upstream_counts),
            downstream_counts=dict(self._downstream[node]),
        )

    # ==== 事件处理 ====

    def on_event(self, event: Event) -> None:
        """
        接收并处理观测事件。

        - ``NodeStartEvent`` / ``NodeEndEvent``：维护节点状态与起止时间；
        - ``TaskInputEvent``：外部注入（``from_node`` 为空字符串）只增加接收方的
          外部输入计数；上游投递同时增加接收方的上游计数与来源方的下游计数；
        - ``TaskSkipEvent``：累加跳过计数；
        - ``TaskStartEvent``：按 ``task_id`` 登记执行中的任务；
        - ``TaskSuccessEvent`` / ``TaskFailEvent``：结束对应任务的执行中状态并累加对应计数。

        :param event: 任意观测事件
        """
        match event:
            case NodeStartEvent():
                with self._lock:
                    self._ensure(event.node)
                    self._status[event.node] = NodeStatus.RUNNING
                    self._start_time[event.node] = event.timestamp
                    self._end_time[event.node] = 0.0
            case NodeEndEvent():
                with self._lock:
                    self._ensure(event.node)
                    self._status[event.node] = NodeStatus.STOPPED
                    self._end_time[event.node] = event.timestamp
            case TaskInputEvent():
                with self._lock:
                    self._ensure(event.node)
                    if event.from_node == "":
                        self._external[event.node] += 1
                    else:
                        self._ensure(event.from_node)
                        self._upstream[event.node][event.from_node] = (
                            self._upstream[event.node].get(event.from_node, 0) + 1
                        )
                        self._downstream[event.from_node][event.node] = (
                            self._downstream[event.from_node].get(event.node, 0) + 1
                        )
            case TaskSkipEvent():
                with self._lock:
                    self._ensure(event.node)
                    self._skip[event.node] += 1
            case TaskStartEvent():
                with self._lock:
                    self._ensure(event.node)
                    self._running[event.node].add(event.task_id)
            case TaskSuccessEvent():
                with self._lock:
                    self._ensure(event.node)
                    self._running[event.node].discard(event.task_id)
                    self._success[event.node] += 1
            case TaskFailEvent():
                with self._lock:
                    self._ensure(event.node)
                    self._running[event.node].discard(event.task_id)
                    self._fail[event.node] += 1
            case _:
                pass

    # ==== 只读视图 ====

    def get_node_metrics(self, node: str) -> NodeMetrics | None:
        """
        获取单个节点的指标快照。

        :param node: 节点名称
        :return: 该节点的指标快照；未登记时返回 ``None``
        """
        with self._lock:
            if node not in self._status:
                return None
            return self._build(node)

    def get_graph_metrics(self) -> dict[str, NodeMetrics]:
        """
        获取整图所有节点的指标快照。

        :return: 节点名称到指标快照的映射
        """
        with self._lock:
            return {node: self._build(node) for node in self._status}
