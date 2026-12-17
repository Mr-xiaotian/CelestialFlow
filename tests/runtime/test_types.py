from __future__ import annotations

from dataclasses import FrozenInstanceError

from celestialflow.runtime.util_types import (
    CTreeEvent,
    NodeStatus,
    TerminationIdPool,
    TerminationSignal,
)


class TestUtilTypes:
    # ---- TerminationSignal ----

    def test_termination_signal_default(self):
        """默认参数构造"""
        sig = TerminationSignal()
        assert sig.id == -1
        assert sig.source == "input"

    def test_termination_signal_custom(self):
        """自定义参数构造"""
        sig = TerminationSignal(_id=42, source="queue")
        assert sig.id == 42
        assert sig.source == "queue"

    def test_termination_signal_partial_kwargs(self):
        """只传部分关键字参数"""
        sig = TerminationSignal(source="scheduler")
        assert sig.id == -1
        assert sig.source == "scheduler"

    # ---- TerminationIdPool ----

    def test_termination_id_pool_non_empty(self):
        """非空列表构造"""
        pool = TerminationIdPool([1, 2, 3])
        assert pool.ids == [1, 2, 3]

    def test_termination_id_pool_empty(self):
        """空列表边界"""
        pool = TerminationIdPool([])
        assert pool.ids == []

    def test_termination_id_pool_single(self):
        """单元素列表"""
        pool = TerminationIdPool([0])
        assert pool.ids == [0]

    # ---- NodeStatus ----

    def test_stage_status_values(self):
        """枚举值正确"""
        assert NodeStatus.NOT_STARTED == 0
        assert NodeStatus.RUNNING == 1
        assert NodeStatus.STOPPED == 2

    def test_stage_status_intenum_behavior(self):
        """IntEnum 可与整数比较"""
        assert isinstance(NodeStatus.NOT_STARTED, int)
        assert NodeStatus.NOT_STARTED < NodeStatus.RUNNING
        assert NodeStatus.RUNNING < NodeStatus.STOPPED
        assert NodeStatus.STOPPED > 1

    def test_stage_status_len(self):
        """枚举成员数量"""
        assert len(NodeStatus) == 3

    # ---- CTreeEvent ----

    def test_ctree_event_task_values(self):
        """任务相关常量"""
        assert CTreeEvent.TASK_INPUT == "task.input"
        assert CTreeEvent.TASK_SUCCESS == "task.success"
        assert CTreeEvent.TASK_ERROR == "task.error"
        assert CTreeEvent.TASK_RETRY == "task.retry"
        assert CTreeEvent.TASK_SKIP == "task.skip"

    def test_ctree_event_termination_values(self):
        """终止相关常量"""
        assert CTreeEvent.TERMINATION_INPUT == "termination.input"
        assert CTreeEvent.TERMINATION_MERGE == "termination.merge"


# 运行方式：
#   python -m pytest tests/runtime/test_types.py -v
