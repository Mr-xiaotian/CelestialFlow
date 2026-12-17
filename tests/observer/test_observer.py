import io
from contextlib import redirect_stderr

import pytest

from celestialflow import (
    Observer,
    ObserverHub,
    TaskChain,
    TaskExecutor,
    TaskGraph,
)
from celestialflow.observer import (
    Event,
    GraphEndEvent,
    GraphStartEvent,
    MetricsObserver,
    NodeEndEvent,
    NodeStartEvent,
    TaskFailEvent,
    TaskInputEvent,
    TaskRetryEvent,
    TaskSkipEvent,
    TaskStartEvent,
    TaskSuccessEvent,
    TerminationInputEvent,
    TerminationMergeEvent,
)
from celestialflow.runtime.util_errors import ConfigurationError
from conftest import metrics_of


# =========================
# 快速测试函数（无副作用）
# =========================
def add_one(x):
    """测试用同步加一函数。"""
    return x + 1


def double(x):
    """测试用同步乘二函数。"""
    return x * 2


def raise_on_negative(x):
    """测试用函数，负数时抛出异常。"""
    if x < 0:
        raise ValueError(f"negative value: {x}")
    return x * 10


async def async_add_one(x):
    """测试用异步加一函数。"""
    return x + 1


class RetryOnceThenSucceed:
    """首次抛可重试异常，第二次返回 ``x + 1``。"""

    __name__ = "RetryOnceThenSucceed"

    def __init__(self):
        """初始化调用计数。"""
        self.calls = 0

    def __call__(self, x):
        """首次抛错，第二次返回加一结果。"""
        self.calls += 1
        if self.calls == 1:
            raise ValueError("retry once")
        return x + 1


class RecordingObserver(Observer):
    """记录收到的全部事件。"""

    def __init__(self):
        """初始化事件记录列表。"""
        self.events = []

    def on_event(self, event: Event) -> None:
        """记录收到的观测事件。"""
        self.events.append(event)


def _only(events, event_type):
    """筛选出指定类型的事件。"""
    return [event for event in events if isinstance(event, event_type)]


class TestExecutorObserver:
    def test_observer_receives_full_lifecycle(self):
        """observer 在执行过程中收到完整生命周期事件"""
        observer = RecordingObserver()
        executor = TaskExecutor("ObserverTest", add_one, execution_mode="serial")
        executor.add_observer(observer)
        executor.run([1, 2, 3])

        starts = _only(observer.events, NodeStartEvent)
        ends = _only(observer.events, NodeEndEvent)
        inputs = _only(observer.events, TaskInputEvent)
        successes = _only(observer.events, TaskSuccessEvent)

        assert len(starts) == 1
        assert len(ends) == 1
        assert len(inputs) == 3
        assert len(successes) == 3

        assert starts[0].node == "ObserverTest"
        assert starts[0].start_time > 0
        assert ends[0].end_time > 0
        assert all(event.from_node is None for event in inputs)
        assert all(event.parent_ids == () for event in inputs)
        assert observer.events[-1] is ends[0]

    def test_task_success_event_carries_payload_and_ids(self):
        """任务成功事件携带任务、结果与事件 ID"""
        observer = RecordingObserver()
        executor = TaskExecutor("SuccessPayload", double, execution_mode="serial")
        executor.add_observer(observer)
        executor.run([21])

        success = _only(observer.events, TaskSuccessEvent)[0]
        assert success.task == 21
        assert success.result == 42
        assert success.node == "SuccessPayload"
        assert success.task_id != success.success_id
        assert success.success_id > success.task_id

    def test_task_start_event_carries_payload_and_precedes_success(self):
        """任务开始事件携带任务、输入 ID 与开始时间，并先于成功事件发出"""
        observer = RecordingObserver()
        executor = TaskExecutor("StartPayload", double, execution_mode="serial")
        executor.add_observer(observer)
        executor.run([21])

        start = _only(observer.events, TaskStartEvent)[0]
        input_event = _only(observer.events, TaskInputEvent)[0]
        success = _only(observer.events, TaskSuccessEvent)[0]
        assert start.task == 21
        assert start.task_repr == "(21)"
        assert start.node == "StartPayload"
        assert start.task_id == input_event.input_id == success.task_id
        assert start.start_time > 0
        assert observer.events.index(input_event) < observer.events.index(start)
        assert observer.events.index(start) < observer.events.index(success)

    def test_skipped_task_does_not_emit_start_event(self):
        """被跳过的任务不发出开始事件"""
        observer = RecordingObserver()
        executor = TaskExecutor(
            "SkipStart",
            add_one,
            execution_mode="serial",
            skip_func=lambda x: x == 0,
        )
        executor.add_observer(observer)
        executor.run([0, 1, 2])

        assert len(_only(observer.events, TaskSkipEvent)) == 1
        assert len(_only(observer.events, TaskStartEvent)) == 2


    def test_observer_with_errors(self):
        """observer 收到失败事件"""

        class CountObserver(Observer):
            def __init__(self):
                """初始化成功与失败计数。"""
                self.successes = 0
                self.failures = 0

            def on_event(self, event: Event) -> None:
                """累计成功与失败任务数量。"""
                match event:
                    case TaskSuccessEvent():
                        self.successes += 1
                    case TaskFailEvent():
                        self.failures += 1

        observer = CountObserver()
        executor = TaskExecutor(
            "ObserverErrorTest", raise_on_negative, execution_mode="serial"
        )
        executor.add_observer(observer)
        executor.run([1, -1, 2])

        assert observer.successes == 2
        assert observer.failures == 1

    def test_observer_receives_skip_callback(self):
        """observer 收到跳过任务事件"""

        class SkipObserver(Observer):
            def __init__(self):
                """初始化跳过计数。"""
                self.skipped = 0

            def on_event(self, event: Event) -> None:
                """累计跳过任务数量。"""
                match event:
                    case TaskSkipEvent():
                        self.skipped += 1

        observer = SkipObserver()
        executor = TaskExecutor(
            "ObserverSkipTest",
            add_one,
            execution_mode="serial",
            skip_func=lambda x: x == 0,
        )
        executor.add_observer(observer)
        executor.run([0, 1, 2])

        assert observer.skipped == 1

    def test_no_observer_works(self):
        """没有 observer 时正常运行"""
        executor = TaskExecutor("NoObserver", add_one, execution_mode="serial")
        executor.run([1, 2, 3])
        assert metrics_of(executor).get_node_metrics(executor.get_name()).succeeded == 3

    def test_multiple_observers(self):
        """多个 observer 同时收到回调"""

        class Counter(Observer):
            def __init__(self):
                """初始化成功计数。"""
                self.count = 0

            def on_event(self, event: Event) -> None:
                """累计成功回调次数。"""
                match event:
                    case TaskSuccessEvent():
                        self.count += 1

        o1, o2 = Counter(), Counter()
        executor = TaskExecutor("MultiObserver", add_one, execution_mode="serial")
        executor.add_observer(o1)
        executor.add_observer(o2)
        executor.run([1, 2])

        assert o1.count == 2
        assert o2.count == 2

    def test_task_input_reports_upstream_source(self):
        """上游下发的任务会触发携带 from_node 的输入事件"""
        upstream = TaskExecutor("up", add_one)
        downstream = TaskExecutor("down", double)
        observer = RecordingObserver()

        graph = TaskGraph("upstream_source_graph")
        graph.set_nodes([upstream, downstream])
        graph.connect([upstream], [downstream])
        graph.add_observer(observer)
        graph.run({"up": [1, 2]})

        inputs = _only(observer.events, TaskInputEvent)
        upstream_inputs = [event for event in inputs if event.from_node is not None]
        successes = {
            event.success_id: event
            for event in _only(observer.events, TaskSuccessEvent)
            if event.node == "up"
        }
        assert len(upstream_inputs) == 2
        assert all(event.node == "down" for event in upstream_inputs)
        assert all(event.from_node == "up" for event in upstream_inputs)
        assert all(len(event.parent_ids) == 1 for event in upstream_inputs)
        assert {event.parent_ids[0] for event in upstream_inputs} == set(successes)


class TestExtendedObserver:
    def test_observer_receives_retry_and_termination_events(self):
        """重试与终止信号相关事件也会分发给观察者"""
        observer = RecordingObserver()
        executor = TaskExecutor(
            "RetryTermination",
            RetryOnceThenSucceed(),
            execution_mode="serial",
            max_retries=1,
        )
        executor.set_retry_exceptions(ValueError)
        executor.add_observer(observer)
        executor.run([1])

        retries = _only(observer.events, TaskRetryEvent)
        term_inputs = _only(observer.events, TerminationInputEvent)
        merges = _only(observer.events, TerminationMergeEvent)

        assert len(_only(observer.events, TaskStartEvent)) == 1
        assert len(retries) == 1
        assert retries[0].node == "RetryTermination"
        assert retries[0].fail_times == 1
        assert retries[0].delay_time == 0.0
        assert len(term_inputs) == 1
        assert term_inputs[0].node == "RetryTermination"
        assert len(merges) == 1
        assert merges[0].node == "RetryTermination"


class TestObserverHub:
    def test_hub_explicitly_overrides_every_observer_method(self):
        """hub 必须显式实现 Observer 协议的每个方法（防止转发漂移）"""
        protocol_methods = {
            name for name in vars(Observer) if name.startswith("on_")
        }
        assert protocol_methods
        for name in protocol_methods:
            assert name in vars(ObserverHub), f"ObserverHub must override {name}"

    def test_hub_isolates_observer_exception(self):
        """单个 observer 抛异常不会中断其余 observer 的分发"""

        class Boom(Observer):
            def on_event(self, event: Event) -> None:
                """成功事件直接抛异常。"""
                match event:
                    case TaskSuccessEvent():
                        msg = "observer boom"
                        raise RuntimeError(msg)

        class Counter(Observer):
            def __init__(self):
                """初始化成功计数。"""
                self.count = 0

            def on_event(self, event: Event) -> None:
                """累计成功回调次数。"""
                match event:
                    case TaskSuccessEvent():
                        self.count += 1

        counter = Counter()
        executor = TaskExecutor("HubIsolation", add_one, execution_mode="serial")
        executor.add_observer(Boom())
        executor.add_observer(counter)

        buffer = io.StringIO()
        with redirect_stderr(buffer):
            executor.run([1, 2])

        assert counter.count == 2
        assert "observer boom" in buffer.getvalue()

    def test_hub_handle_exception_backstops_failing_observer_handler(self):
        """观察者的 handle_exception 自身抛异常时，由 hub 兜底且不中断分发"""

        class Boom(Observer):
            def on_event(self, event: Event) -> None:
                """成功事件直接抛异常。"""
                match event:
                    case TaskSuccessEvent():
                        msg = "observer boom"
                        raise RuntimeError(msg)

            def handle_exception(self, exception: Exception) -> None:
                """错误处理器自身也抛异常。"""
                msg = "handler boom"
                raise ValueError(msg)

        class Counter(Observer):
            def __init__(self):
                """初始化成功计数。"""
                self.count = 0

            def on_event(self, event: Event) -> None:
                """累计成功回调次数。"""
                match event:
                    case TaskSuccessEvent():
                        self.count += 1

        counter = Counter()
        executor = TaskExecutor("HubBackstop", add_one, execution_mode="serial")
        executor.add_observer(Boom())
        executor.add_observer(counter)

        buffer = io.StringIO()
        with redirect_stderr(buffer):
            executor.run([1, 2])

        assert counter.count == 2
        assert "observer boom" in buffer.getvalue()
        assert "handler boom" in buffer.getvalue()

    def test_hub_rejects_cyclic_registration(self):
        """hub 拒绝会形成循环引用的注册"""
        a = ObserverHub()
        b = ObserverHub()
        a.add_observer(b)

        with pytest.raises(ConfigurationError):
            b.add_observer(a)

        with pytest.raises(ConfigurationError):
            a.add_observer(a)

    def test_find_returns_direct_observer(self):
        """find 命中本层注册的观察者"""
        observer = RecordingObserver()
        hub = ObserverHub()
        hub.add_observer(observer)

        assert hub.find(RecordingObserver) is observer

    def test_find_returns_none_when_missing(self):
        """find 未命中时返回 None"""
        hub = ObserverHub()
        hub.add_observer(RecordingObserver())

        assert hub.find(MetricsObserver) is None

    def test_find_recurses_into_nested_hub(self):
        """find 会递归进入嵌套 hub"""
        observer = RecordingObserver()
        nested = ObserverHub()
        nested.add_observer(observer)
        outer = ObserverHub()
        outer.add_observer(nested)

        assert outer.find(RecordingObserver) is observer

    def test_find_prefers_direct_registration_over_nested(self):
        """本层直接注册的观察者优先于嵌套 hub 中的匹配"""
        nested = ObserverHub()
        nested.add_observer(RecordingObserver())
        local = RecordingObserver()
        outer = ObserverHub()
        outer.add_observer(nested)
        outer.add_observer(local)

        assert outer.find(RecordingObserver) is local

    def test_find_matches_subclass(self):
        """find 使用 isinstance 匹配，子类实例同样命中"""
        class CustomRecording(RecordingObserver):
            pass

        observer = CustomRecording()
        hub = ObserverHub()
        hub.add_observer(observer)

        assert hub.find(RecordingObserver) is observer

    def test_find_returns_first_registered_match(self):
        """同一层存在多个匹配时返回最先注册的"""
        first = RecordingObserver()
        second = RecordingObserver()
        hub = ObserverHub()
        hub.add_observer(first)
        hub.add_observer(second)

        assert hub.find(RecordingObserver) is first


class TestGraphObserver:
    def test_graph_observer_receives_all_nodes(self):
        """图级观察者收到所有节点的事件"""
        upstream = TaskExecutor("up", add_one)
        downstream = TaskExecutor("down", double)
        graph = TaskGraph("graph_observer_all_nodes")
        graph.set_nodes([upstream, downstream])
        graph.connect([upstream], [downstream])

        observer = RecordingObserver()
        graph.add_observer(observer)
        graph.run({"up": [1, 2]})

        starts = _only(observer.events, NodeStartEvent)
        ends = _only(observer.events, NodeEndEvent)
        assert {event.node for event in starts} == {"up", "down"}
        assert {event.node for event in ends} == {"up", "down"}

        sources = [
            (event.node, event.from_node)
            for event in _only(observer.events, TaskInputEvent)
        ]
        assert sources.count(("up", None)) == 2
        assert sources.count(("down", "up")) == 2
        assert len(_only(observer.events, TaskSuccessEvent)) == 4

    def test_node_local_observer_runs_before_graph_observer(self):
        """同一节点内，节点本地观察者先于图级观察者被调用"""
        order = []

        class Tagged(Observer):
            def __init__(self, tag):
                """记录标签。"""
                self.tag = tag

            def on_event(self, event: Event) -> None:
                """记录成功事件到达顺序。"""
                match event:
                    case TaskSuccessEvent():
                        order.append(self.tag)

        graph = TaskGraph("graph_observer_order")
        node = TaskExecutor("only", add_one)
        graph.set_nodes([node])
        node.add_observer(Tagged("node"))
        graph.add_observer(Tagged("graph"))
        graph.run({"only": [1]})

        assert order == ["node", "graph"]

    def test_graph_hub_is_injected_as_object(self):
        """注入的是 hub 对象本身：run 之后再注册的图级观察者依然生效"""
        graph = TaskGraph("graph_observer_injected_object")
        node = TaskExecutor("only", add_one)
        graph.set_nodes([node])
        graph.run({"only": [1]})

        late = RecordingObserver()
        graph.add_observer(late)
        node.observers.on_event(
            TaskSuccessEvent("only", 1, "(1)", 2, "(2)", 0.0, 1, 2)
        )

        assert len(_only(late.events, TaskSuccessEvent)) == 1

    @pytest.mark.asyncio
    async def test_run_async_injects_graph_observers(self):
        """run_async 路径同样完成注入"""
        graph = TaskGraph("graph_observer_async", graph_mode="async")
        node = TaskExecutor("only", async_add_one, execution_mode="async")
        graph.set_nodes([node])

        observer = RecordingObserver()
        graph.add_observer(observer)
        await graph.run_async({"only": [1]})

        assert {event.node for event in _only(observer.events, NodeStartEvent)} == {
            "only"
        }
        assert len(_only(observer.events, TaskSuccessEvent)) == 1

    def test_graph_observer_receives_graph_events(self):
        """图级观察者收到任务图启动/结束事件"""
        graph = TaskGraph("graph_event_observer")
        node = TaskExecutor("only", add_one)
        graph.set_nodes([node])
        observer = RecordingObserver()
        graph.add_observer(observer)
        graph.run({"only": [1]})

        starts = _only(observer.events, GraphStartEvent)
        ends = _only(observer.events, GraphEndEvent)
        assert len(starts) == 1
        assert starts[0].graph == "graph_event_observer"
        assert starts[0].graph_mode == "serial"
        # 图元信息随启动事件一并携带，供 observer 侧上报使用。
        assert starts[0].nodes == ["only"]
        assert starts[0].edges == {"only": []}
        assert starts[0].source_nodes == ["only"]
        assert starts[0].node_meta["only"]["class_name"] == "TaskExecutor"
        assert starts[0].is_dag is True
        assert starts[0].start_time > 0
        assert len(ends) == 1
        assert ends[0].graph == "graph_event_observer"
        assert ends[0].end_time > 0

    def test_structure_supports_graph_observer(self):
        """结构类（TaskChain）同样支持图级观察者"""
        chain = TaskChain(
            "chain_observer",
            [TaskExecutor("a", add_one), TaskExecutor("b", double)],
        )
        observer = RecordingObserver()
        chain.add_observer(observer)
        chain.run({"a": [1]})

        assert {event.node for event in _only(observer.events, NodeStartEvent)} == {
            "a",
            "b",
        }

    def test_graph_rejects_cycle_between_graph_and_node_hub(self):
        """把 node hub 注册进 graph hub 后，注入会因循环引用而失败"""
        graph = TaskGraph("graph_observer_cycle")
        node = TaskExecutor("only", add_one)
        graph.set_nodes([node])
        graph.add_observer(node.observers)

        with pytest.raises(ConfigurationError):
            graph.run({"only": [1]})
