"""``MetricsObserver`` 单元测试。"""

from celestialflow.observer import (
    MetricsObserver,
    NodeEndEvent,
    NodeStartEvent,
    TaskFailEvent,
    TaskInputEvent,
    TaskSkipEvent,
    TaskStartEvent,
    TaskSuccessEvent,
)
from celestialflow.runtime.util_types import NodeStatus


def _external_input(node: str) -> TaskInputEvent:
    """构造外部注入任务输入事件。"""
    return TaskInputEvent(
        node=node,
        task=1,
        task_repr="(1)",
        input_id=1,
        parent_ids=(),
        from_node="",
        timestamp=1.0,
    )


def _upstream_input(node: str, from_node: str) -> TaskInputEvent:
    """构造上游投递任务输入事件。"""
    return TaskInputEvent(
        node=node,
        task=1,
        task_repr="(1)",
        input_id=2,
        parent_ids=(1,),
        from_node=from_node,
        timestamp=1.0,
    )


class TestMetricsObserverStorage:
    def test_unknown_node_returns_none(self):
        """未登记节点的读取应返回 ``None``。"""
        assert MetricsObserver().get_node_metrics("ghost") is None


class TestMetricsObserverEvents:
    def test_external_input_counted(self):
        """外部输入只增加接收方计数。"""
        observer = MetricsObserver()

        observer.on_event(_external_input("a"))

        metrics = observer.get_node_metrics("a")
        assert metrics is not None
        assert metrics.external_input == 1
        assert metrics.input_total == 1

    def test_upstream_input_updates_both_sides(self):
        """上游投递同时写接收方上游计数与来源方下游计数。"""
        observer = MetricsObserver()
        observer.on_event(_upstream_input("dst", "src"))

        dst = observer.get_node_metrics("dst")
        src = observer.get_node_metrics("src")
        assert dst is not None and src is not None
        assert dst.upstream_counts == {"src": 1}
        assert dst.upstream_input == 1
        assert src.downstream_counts == {"dst": 1}

    def test_success_fail_skip_counts(self):
        """成功/失败/跳过事件分别写入对应计数。"""
        observer = MetricsObserver()

        observer.on_event(TaskSuccessEvent("a", 1, "(1)", 2, "(2)", 0.0, 1, 2, 1.0))
        observer.on_event(TaskFailEvent("a", 1, "(1)", ValueError("x"), 1, 2, 1.0))
        observer.on_event(TaskSkipEvent("a", 1, "(1)", 1, 2, 1.0))

        metrics = observer.get_node_metrics("a")
        assert metrics is not None
        assert metrics.succeeded == 1
        assert metrics.failed == 1
        assert metrics.skipped == 1
        assert metrics.processed == 3
        assert metrics.running == 0

    def test_start_and_terminal_events_update_running_count(self):
        """开始事件登记执行中任务，成功/失败结束对应任务的执行中状态。"""
        observer = MetricsObserver()

        observer.on_event(TaskStartEvent("a", 1, "(1)", 10, 1.0))
        observer.on_event(TaskStartEvent("a", 2, "(2)", 11, 1.0))
        started = observer.get_node_metrics("a")
        assert started is not None
        assert started.running == 2

        observer.on_event(TaskSuccessEvent("a", 1, "(1)", 2, "(2)", 0.0, 10, 12, 2.0))
        after_success = observer.get_node_metrics("a")
        assert after_success is not None
        assert after_success.running == 1

        observer.on_event(TaskFailEvent("a", 2, "(2)", ValueError("x"), 11, 13, 2.0))
        after_fail = observer.get_node_metrics("a")
        assert after_fail is not None
        assert after_fail.running == 0

    def test_terminal_without_start_does_not_affect_running_tasks(self):
        """未开始任务的失败事件不会扣减其他执行中任务的计数。"""
        observer = MetricsObserver()

        observer.on_event(TaskStartEvent("a", 1, "(1)", 10, 1.0))
        observer.on_event(TaskFailEvent("a", 2, "(2)", ValueError("x"), 11, 12, 2.0))

        metrics = observer.get_node_metrics("a")
        assert metrics is not None
        assert metrics.running == 1
        assert metrics.failed == 1

    def test_node_status_transitions(self):
        """节点启停事件应维护运行状态。"""
        observer = MetricsObserver()
        observer.on_event(NodeStartEvent("a", "serial", 1, 10.0))
        running = observer.get_node_metrics("a")
        assert running is not None
        assert running.status == NodeStatus.RUNNING
        assert running.start_time == 10.0
        assert running.end_time == 0.0

        observer.on_event(NodeEndEvent("a", "serial", 1, 0.5, 20.0))
        stopped = observer.get_node_metrics("a")
        assert stopped is not None
        assert stopped.status == NodeStatus.STOPPED
        assert stopped.end_time == 20.0


class TestMetricsObserverGraphView:
    def test_cells_are_isolated_between_nodes(self):
        """不同节点的存储格互不影响。"""
        observer = MetricsObserver()
        observer.on_event(NodeStartEvent("a", "serial", 1, 1.0))
        observer.on_event(NodeStartEvent("b", "serial", 1, 2.0))

        observer.on_event(TaskSuccessEvent("a", 1, "(1)", 2, "(2)", 0.0, 1, 2, 1.0))

        a = observer.get_node_metrics("a")
        b = observer.get_node_metrics("b")
        assert a is not None and b is not None
        assert a.succeeded == 1
        assert b.succeeded == 0

    def test_graph_metrics_covers_all_registered_nodes(self):
        """``get_graph_metrics`` 应覆盖所有已登记节点。"""
        observer = MetricsObserver()
        observer.on_event(NodeStartEvent("a", "serial", 1, 1.0))
        observer.on_event(NodeStartEvent("b", "serial", 1, 2.0))

        snapshot = observer.get_graph_metrics()

        assert set(snapshot) == {"a", "b"}
