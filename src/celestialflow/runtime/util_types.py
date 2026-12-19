# runtime/util_types.py
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Protocol


class FunnelTerminationSignal:
    """用于在funnel中标记终止的哨兵对象"""
    pass

class TerminationSignal:
    """用于标记任务队列终止的哨兵对象"""

    id: int
    source: str

    def __init__(self, _id: int = -1, source: str = "input") -> None:
        """
        初始化终止信号。

        :param _id: 终止信号 ID，默认 -1
        :param source: 信号来源标识，默认 "input"
        """
        self.id = _id
        self.source = source


# 单例终止信号
TERMINATION_SIGNAL = TerminationSignal()


class TerminationIdPool:
    """终止信号id池，用于存储所有已接收的终止信号"""

    ids: list[int]

    def __init__(self, ids: list[int]) -> None:
        """
        初始化终止信号 ID 池。

        :param ids: 终止信号 ID 列表
        """
        self.ids = ids


class NodeStatus(IntEnum):
    """Node 生命周期状态枚举。"""

    NOT_STARTED = 0
    RUNNING = 1
    STOPPED = 2


class CTreeEvent:
    """CelestialTree 事件名称常量"""

    TASK_INPUT: str = "task.input"
    TASK_SUCCESS: str = "task.success"
    TASK_ERROR: str = "task.error"
    TASK_RETRY: str = "task.retry"
    TASK_SKIP: str = "task.skip"
    TERMINATION_INPUT: str = "termination.input"
    TERMINATION_MERGE: str = "termination.merge"


@dataclass(frozen=True, slots=True)
class NodeMetrics:
    """单节点指标快照（只读 DTO）。

    :param node: 节点名称
    :param status: 节点生命周期状态
    :param start_time: 节点进入运行状态的墙钟时间（秒）；未启动为 0.0
    :param end_time: 节点退出运行状态的墙钟时间（秒）；未退出为 0.0
    :param external_input: 外部注入任务数
    :param upstream_input: 上游提供任务数
    :param input_total: 输入任务总数（外部注入与上游提供之和）
    :param skipped: 跳过任务数
    :param succeeded: 成功任务数
    :param failed: 失败任务数
    :param processed: 已处理任务数（成功 + 失败 + 跳过）
    :param pending: 待处理任务数（输入任务总数 - 已处理任务数）
    :param running: 正在执行的任务数（已开始且尚未成功或失败，包含重试等待）
    :param upstream_counts: 各上游节点提供的任务数量映射
    :param downstream_counts: 发往各下游节点的任务数量映射
    """

    node: str
    status: NodeStatus
    start_time: float
    end_time: float
    external_input: int
    upstream_input: int
    input_total: int
    skipped: int
    succeeded: int
    failed: int
    processed: int
    pending: int
    running: int
    upstream_counts: dict[str, int]
    downstream_counts: dict[str, int]


class MetricsView(Protocol):
    """指标只读视图协议。

    写模型由指标观察者依据事件维护；本协议只暴露不可变的读取入口，
    供日志、上报等消费者查询，避免把可变内部状态外泄。
    """

    def get_node_metrics(self, node: str) -> NodeMetrics | None:
        """
        获取单个节点的指标快照。

        :param node: 节点名称
        :return: 该节点的指标快照；未登记时返回 ``None``
        """
        ...

    def get_graph_metrics(self) -> dict[str, NodeMetrics]:
        """
        获取整图所有节点的指标快照。

        :return: 节点名称到指标快照的映射
        """
        ...
