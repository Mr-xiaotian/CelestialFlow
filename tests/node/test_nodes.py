"""Tests for :mod:`celestialflow.node.core_nodes`."""

import sqlite3
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import pytest

from celestialflow import TaskExecutor, TaskGraph, TaskRouter, TaskSplitter
from celestialflow.assembly import core_run
from celestialflow.persist.util_sqlite import (
    connect_db,
    insert_record,
    load_task_error_records,
    load_task_result_records,
)
from celestialflow.runtime import TaskEnvelope
from celestialflow.runtime.util_errors import (
    ConfigurationError,
    PersistedError,
)
from celestialflow.runtime.util_types import CTreeEvent
from celestialflow.ticker import TickClock, TickEvent, Ticker
from conftest import lifecycle_db_of, metrics_of


def build_result_dict(executor: TaskExecutor[Any, Any]) -> dict[Any, Any]:
    """按当前公开接口组装任务到结果或错误字符串的映射。"""
    result_dict = dict(executor.get_success_pairs())
    for task, error in executor.get_error_pairs():
        result_dict[task] = str(error)
    return result_dict


def _counts(node: TaskExecutor[Any, Any]) -> dict[str, int]:
    """以字典形式返回节点指标快照，便于沿用旧字段名断言。"""
    metrics = metrics_of(node).get_node_metrics(node.get_name())
    assert metrics is not None
    return {
        "tasks_input": metrics.input_total,
        "tasks_succeeded": metrics.succeeded,
        "tasks_failed": metrics.failed,
        "tasks_skipped": metrics.skipped,
        "tasks_processed": metrics.processed,
        "tasks_pending": metrics.pending,
    }


def _insert_records(sqlite_path: Path, records: list[dict[str, Any]]) -> int:
    """测试辅助：直接向 sqlite 追加记录，重复 input_event_id 时跳过。"""
    conn = connect_db(sqlite_path)
    try:
        inserted = 0
        for record in records:
            try:
                if insert_record(conn, record):
                    inserted += 1
            except sqlite3.IntegrityError:
                continue
        conn.commit()
        return inserted
    finally:
        conn.close()


def add_one(x: int) -> int:
    """测试用同步加一函数。"""
    return x + 1


def double(x: int) -> int:
    """测试用同步乘二函数。"""
    return x * 2


def raise_on_negative(x: int) -> int:
    """负数时抛出异常的测试函数。"""
    if x < 0:
        raise ValueError(f"negative value: {x}")
    return x * 10


async def async_add_one(x: int) -> int:
    """测试用异步加一函数。"""
    return x + 1


async def async_double(x: int) -> int:
    """测试用异步乘二函数。"""
    return x * 2


def split_identity(task: Iterable[int]) -> Iterable[int]:
    """测试用恒等拆分函数：原样返回输入的可迭代对象。"""
    return task


class TestTaskExecutor:
    """覆盖 ``TaskExecutor`` 的执行、回放和配置行为。"""

    def test_serial_basic(self) -> None:
        """串行执行器应能顺序处理全部任务。"""
        executor = TaskExecutor("AddOneSerial", add_one, execution_mode="serial")
        executor.run([1, 2, 3, 4, 5])

        counts = _counts(executor)
        assert counts["tasks_succeeded"] == 5
        assert counts["tasks_failed"] == 0
        assert counts["tasks_pending"] == 0

    def test_serial_with_errors(self) -> None:
        """串行执行器应能记录失败任务及其持久化错误。"""
        executor = TaskExecutor(
            "RaiseOnNegativeSerial",
            raise_on_negative,
            execution_mode="serial",
        )
        executor.run([1, -1, 2, -2, 3])

        result_dict = build_result_dict(executor)
        assert "negative value: -1" in result_dict[-1]
        assert "negative value: -2" in result_dict[-2]

        counts = _counts(executor)
        assert counts["tasks_succeeded"] == 3
        assert counts["tasks_failed"] == 2

        lifecycle_pairs = dict(executor.get_error_pairs())
        assert isinstance(lifecycle_pairs[-1], PersistedError)
        assert lifecycle_pairs[-1].error_type == "ValueError"
        assert "negative value: -1" in lifecycle_pairs[-1].error_message
        assert lifecycle_pairs[-2].error_type == "ValueError"

    def test_serial_retry(self) -> None:
        """命中可重试异常时应在耗尽前继续重试。"""
        call_count = 0

        def flaky(x: int) -> int:
            nonlocal call_count
            call_count += 1
            if call_count <= 2:
                raise RuntimeError("flaky")
            return x + 100

        executor = TaskExecutor(
            "FlakySerialRetry",
            flaky,
            execution_mode="serial",
            max_retries=2,
        )
        executor.set_retry_exceptions(RuntimeError)
        executor.run([1])

        counts = _counts(executor)
        assert counts["tasks_succeeded"] == 1
        assert counts["tasks_failed"] == 0
        assert call_count == 3

    def test_serial_no_retry_for_unmatched_exception(self) -> None:
        """未注册为可重试的异常不应触发重试。"""
        executor = TaskExecutor(
            "RaiseOnNegativeNoRetry",
            raise_on_negative,
            execution_mode="serial",
            max_retries=2,
        )
        executor.set_retry_exceptions(RuntimeError)
        executor.run([-1])

        counts = _counts(executor)
        assert counts["tasks_succeeded"] == 0
        assert counts["tasks_failed"] == 1

    def test_thread_basic(self) -> None:
        """线程模式应能并行处理一批任务。"""
        executor = TaskExecutor(
            "DoubleThread",
            double,
            execution_mode="thread",
            max_workers=4,
        )
        executor.run([1, 2, 3, 4, 5])

        counts = _counts(executor)
        assert counts["tasks_succeeded"] == 5
        assert counts["tasks_failed"] == 0

    @pytest.mark.asyncio
    async def test_async_basic(self) -> None:
        """异步模式应能处理一批任务。"""
        executor = TaskExecutor(
            "AsyncAddOneExecutor",
            async_add_one,
            execution_mode="async",
            max_workers=4,
        )
        await executor.run_async([10, 20, 30])

        assert metrics_of(executor).get_node_metrics(executor.get_name()).succeeded == 3

    @pytest.mark.asyncio
    async def test_async_double(self) -> None:
        """异步执行器应能连续处理多个任务。"""
        executor = TaskExecutor(
            "AsyncDoubleExecutor",
            async_double,
            execution_mode="async",
            max_workers=4,
        )
        await executor.run_async(list(range(20)))

        assert metrics_of(executor).get_node_metrics(executor.get_name()).succeeded == 20

    def test_restore_db(self, tmp_path: Path) -> None:
        """默认应读取属于自己名称的 failed 与 pending 任务。"""
        sqlite_path = tmp_path / "lifecycle.sqlite3"
        appended = _insert_records(
            sqlite_path,
            [
                {
                    "input_event_id": 1,
                    "node": "s1",
                    "status": "failed",
                    "task_json": 1,
                    "error_type": "ValueError",
                    "error_message": "bad",
                    "ts": 1.0,
                },
                {
                    "input_event_id": 2,
                    "node": "s1",
                    "status": "failed",
                    "task_json": 2,
                    "error_type": "ValueError",
                    "error_message": "bad",
                    "ts": 2.0,
                },
                {
                    "input_event_id": 3,
                    "node": "s1",
                    "status": "pending",
                    "task_json": 3,
                    "error_type": "",
                    "error_message": "",
                    "ts": 3.0,
                },
                {
                    "input_event_id": 4,
                    "node": "other",
                    "status": "failed",
                    "task_json": 99,
                    "error_type": "ValueError",
                    "error_message": "bad",
                    "ts": 4.0,
                },
            ],
        )
        assert appended == 4

        executor = TaskExecutor("s1", add_one, execution_mode="serial")
        executor.restore_db(sqlite_path)

        counts = _counts(executor)
        assert counts["tasks_succeeded"] == 3
        assert counts["tasks_failed"] == 0

    def test_restore_db_filters_error_type_when_enabled(
        self, tmp_path: Path
    ) -> None:
        """开启错误类型过滤时只回放命中 retry_exceptions 的记录。"""
        sqlite_path = tmp_path / "lifecycle.sqlite3"
        appended = _insert_records(
            sqlite_path,
            [
                {
                    "input_event_id": 1,
                    "node": "s1",
                    "status": "failed",
                    "task_json": 1,
                    "error_type": "ValueError",
                    "error_message": "bad value",
                    "ts": 1.0,
                },
                {
                    "input_event_id": 2,
                    "node": "s1",
                    "status": "failed",
                    "task_json": 2,
                    "error_type": "RuntimeError",
                    "error_message": "boom",
                    "ts": 2.0,
                },
                {
                    "input_event_id": 3,
                    "node": "s1",
                    "status": "failed",
                    "task_json": 3,
                    "error_type": "RuntimeError",
                    "error_message": "boom again",
                    "ts": 3.0,
                },
            ],
        )
        assert appended == 3

        executor = TaskExecutor("s1", add_one, execution_mode="serial")
        executor.set_retry_exceptions(RuntimeError)
        executor.restore_db(
            sqlite_path,
            statuses=["failed"],
            filter_by_error_type=True,
        )

        counts = _counts(executor)
        assert counts["tasks_succeeded"] == 2
        assert counts["tasks_failed"] == 0

    def test_restore_db_filter_keeps_pending_records(self, tmp_path: Path) -> None:
        """开启错误类型过滤时仍应保留 pending 记录。"""
        sqlite_path = tmp_path / "lifecycle.sqlite3"
        appended = _insert_records(
            sqlite_path,
            [
                {
                    "input_event_id": 1,
                    "node": "s1",
                    "status": "failed",
                    "task_json": 1,
                    "error_type": "ValueError",
                    "error_message": "bad value",
                    "ts": 1.0,
                },
                {
                    "input_event_id": 2,
                    "node": "s1",
                    "status": "failed",
                    "task_json": 2,
                    "error_type": "RuntimeError",
                    "error_message": "boom",
                    "ts": 2.0,
                },
                {
                    "input_event_id": 3,
                    "node": "s1",
                    "status": "pending",
                    "task_json": 3,
                    "error_type": "",
                    "error_message": "",
                    "ts": 3.0,
                },
            ],
        )
        assert appended == 3

        executor = TaskExecutor("s1", add_one, execution_mode="serial")
        executor.set_retry_exceptions(RuntimeError)
        executor.restore_db(sqlite_path, filter_by_error_type=True)

        counts = _counts(executor)
        assert counts["tasks_succeeded"] == 2
        assert counts["tasks_failed"] == 0

    def test_success_persist(self) -> None:
        """成功结果应能通过生命周期缓存读回。"""
        executor = TaskExecutor(
            "AddOneSuccessCache",
            add_one,
            execution_mode="serial",
        )
        executor.run([1, 2, 3])

        result_dict = dict(executor.get_success_pairs())
        assert result_dict[1] == 2
        assert result_dict[2] == 3
        assert result_dict[3] == 4

    def test_graph_run_node_reads_lifecycle_through_nested_hub(self) -> None:
        """图运行时节点可通过嵌套 hub 找到图级 lifecycle 观察者并读回结果。"""
        node = TaskExecutor("OnlyNode", add_one, execution_mode="serial")
        graph = TaskGraph("GraphLifecycleLookup")
        graph.set_nodes([node])
        graph.run({"OnlyNode": [1, 2]})

        assert sorted(node.get_success_pairs()) == [(1, 2), (2, 3)]

    def test_rejects_zero_argument_func(self) -> None:
        """执行函数没有参数时应直接报配置错误。"""

        def no_args() -> int:
            return 1

        with pytest.raises(ConfigurationError):
            TaskExecutor("NoArgsExecutor", no_args, execution_mode="serial")

    def test_rejects_multi_argument_func(self) -> None:
        """执行函数存在多个参数时应直接报配置错误。"""

        def two_args(x: int, y: int) -> int:
            return x + y

        with pytest.raises(ConfigurationError):
            TaskExecutor("TwoArgsExecutor", two_args, execution_mode="serial")

    def test_name_and_execution_mode(self) -> None:
        """任务执行器应暴露自身名称和执行模式。"""
        executor = TaskExecutor("AddOneSummary", add_one, execution_mode="serial")
        assert executor.get_name() == "AddOneSummary"
        assert executor.execution_mode == "serial"

    def test_get_metrics_returns_view_after_run(self) -> None:
        """运行前 get_metrics 为 None，运行后返回可读的指标视图。"""
        executor = TaskExecutor("MetricsAccess", add_one, execution_mode="serial")
        assert executor.get_metrics() is None

        executor.run([1, 2])

        metrics = executor.get_metrics()
        assert metrics is not None
        node_metrics = metrics.get_node_metrics("MetricsAccess")
        assert node_metrics is not None
        assert node_metrics.succeeded == 2

    def test_fanout_downstream_records_result_as_input(self) -> None:
        """普通 executor 扇出时，下游的输入应记录上游的结果，而非上游的输入。"""

        def times_ten(x: int) -> int:
            return x * 10

        upstream = TaskExecutor("up", add_one)
        downstream = TaskExecutor("down", times_ten)
        graph = TaskGraph("test_executor_fanout_downstream_payload")
        graph.set_nodes([upstream, downstream])
        graph.connect([upstream], [downstream])
        graph.run({"up": [1, 2]})

        # up: 1->2, 2->3；down 应以 [2, 3] 作为输入并产出 [20, 30]
        assert load_task_result_records(lifecycle_db_of(graph), "down") == [
            (2, 20),
            (3, 30),
        ]


class TestTaskSkip:
    """覆盖 ``skip_func`` / ``handle_task_skip`` 的跳过行为。"""

    def test_no_skip_func_executes_all_tasks(self) -> None:
        """未配置 ``skip_func`` 时任何任务都不应被跳过。"""
        executor = TaskExecutor("SkipDefault", add_one, execution_mode="serial")
        executor.run([1, 2, 3])

        counts = _counts(executor)
        assert counts["tasks_skipped"] == 0
        assert counts["tasks_succeeded"] == 3

    def test_serial_skip_matching_tasks(self) -> None:
        """命中跳过的任务不执行 func，且计入 tasks_skipped。"""
        executed: list[int] = []

        def record_exec(x: int) -> int:
            executed.append(x)
            return x + 1

        executor = TaskExecutor(
            "SkipSerial",
            record_exec,
            execution_mode="serial",
            skip_func=lambda x: x % 2 == 0,
        )
        executor.run([1, 2, 3, 4, 5])

        assert executed == [1, 3, 5]
        counts = _counts(executor)
        assert counts["tasks_skipped"] == 2
        assert counts["tasks_succeeded"] == 3
        assert counts["tasks_failed"] == 0
        assert counts["tasks_pending"] == 0

    def test_thread_skip(self) -> None:
        """线程模式下跳过判定同样生效。"""
        executor = TaskExecutor(
            "SkipThread",
            double,
            execution_mode="thread",
            max_workers=4,
            skip_func=lambda x: x < 0,
        )
        executor.run([1, -1, 2, -2, 3])

        counts = _counts(executor)
        assert counts["tasks_skipped"] == 2
        assert counts["tasks_succeeded"] == 3

    @pytest.mark.asyncio
    async def test_async_skip(self) -> None:
        """异步模式下跳过判定同样生效。"""
        executor = TaskExecutor(
            "SkipAsync",
            async_add_one,
            execution_mode="async",
            max_workers=4,
            skip_func=lambda x: x == 0,
        )
        await executor.run_async([0, 1, 2])

        counts = _counts(executor)
        assert counts["tasks_skipped"] == 1
        assert counts["tasks_succeeded"] == 2

    def test_skip_does_not_consume_retries(self) -> None:
        """被跳过的任务不调用 func，也不触发重试或失败处理。"""
        call_count = 0

        def always_fail(x: int) -> int:
            nonlocal call_count
            call_count += 1
            raise ValueError("boom")

        executor = TaskExecutor(
            "SkipNoRetry",
            always_fail,
            execution_mode="serial",
            max_retries=3,
            skip_func=lambda x: x == 0,
        )
        executor.set_retry_exceptions(ValueError)
        executor.run([0])

        assert call_count == 0
        counts = _counts(executor)
        assert counts["tasks_skipped"] == 1
        assert counts["tasks_failed"] == 0

    def test_set_skip_func_none_disables_skip(self) -> None:
        """``set_skip_func(None)`` 应清除跳过判定，任务恢复正常执行。"""
        executed: list[int] = []

        def record_exec(x: int) -> int:
            executed.append(x)
            return x + 1

        executor = TaskExecutor(
            "SkipReset",
            record_exec,
            execution_mode="serial",
            skip_func=lambda x: True,
        )
        executor.set_skip_func(None)
        executor.run([1, 2])

        assert executed == [1, 2]
        assert metrics_of(executor).get_node_metrics(executor.get_name()).skipped == 0

    def test_skip_func_signature_validation(self) -> None:
        """``skip_func`` 必须接受恰好一个位置参数。"""

        def zero_args() -> bool:
            return True

        def two_args(x: int, y: int) -> bool:
            return True

        with pytest.raises(ConfigurationError):
            TaskExecutor("SkipZeroArgs", add_one, skip_func=zero_args)

        with pytest.raises(ConfigurationError):
            TaskExecutor("SkipTwoArgs", add_one, skip_func=two_args)

    def test_skip_overridden_handler_receives_envelope(self) -> None:
        """``handle_task_skip`` 可被覆写并拿到被跳过的任务。"""

        class RecordingSkipExecutor(TaskExecutor[int, int]):
            def __init__(self) -> None:
                super().__init__(
                    "SkipOverride",
                    add_one,
                    execution_mode="serial",
                    skip_func=lambda x: x < 0,
                )
                self.skipped: list[int] = []

            def handle_task_skip(self, task_envelope: TaskEnvelope[int]) -> None:
                self.skipped.append(task_envelope.get_task())
                super().handle_task_skip(task_envelope)

        executor = RecordingSkipExecutor()
        executor.run([-1, 1, -2])

        assert executor.skipped == [-1, -2]
        assert metrics_of(executor).get_node_metrics(executor.get_name()).skipped == 2

    def test_skip_full_chain(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """跳过任务应发布 ``task.skip`` 事件，并在 lifecycle 中留下 skipped 记录。"""
        monkeypatch.chdir(tmp_path)

        class RecordingEventClient:
            """记录事件类型的最小事件客户端，结构上满足 ``EventClient`` 协议。"""

            def __init__(self) -> None:
                self.events: list[str] = []
                self._next_id = 1000

            def emit(
                self,
                type_: str,
                parents: list[int] | None = None,
                message: str | None = None,
                payload: list[Any] | dict[str, Any] | None = None,
            ) -> int:
                self.events.append(type_)
                self._next_id += 1
                return self._next_id

        ctree = RecordingEventClient()
        executor = TaskExecutor(
            "SkipChain",
            add_one,
            execution_mode="serial",
            skip_func=lambda x: x < 0,
        )
        executor.set_ctree(ctree)
        executor.run([-1, 1, -2])

        assert ctree.events.count(CTreeEvent.TASK_SKIP) == 2

        db_path = lifecycle_db_of(executor)
        conn = sqlite3.connect(db_path)
        try:
            statuses = [
                str(row[0])
                for row in conn.execute(
                    "SELECT status FROM status WHERE node = 'SkipChain' ORDER BY id ASC"
                ).fetchall()
            ]
        finally:
            conn.close()

        assert statuses == ["skipped", "success", "skipped"]


class TestTaskSplitter:
    """覆盖 ``TaskSplitter`` 的拆分行为。"""

    def test_splitter_init(self) -> None:
        """TaskSplitter 默认应为串行执行模式，且尚未绑定下游。"""
        splitter = TaskSplitter("Splitter", split_identity)
        assert splitter.execution_mode == "serial"
        assert list(splitter.yield_queue.get_target_names()) == []

    def test_splitter_process_success(self) -> None:
        """拆分成功后，下游应收到独立子任务。"""

        def noop(x: int) -> int:
            return x

        splitter = TaskSplitter("S", split_identity)
        worker = TaskExecutor("A", noop)

        graph = TaskGraph("test_splitter_process_success")
        graph.set_nodes([splitter, worker])
        graph.connect([splitter], [worker])
        graph.run({"S": [[1, 2, 3]]})

        # 每个子任务应作为独立任务到达下游，并各自计一次发送
        assert metrics_of(graph).get_node_metrics(splitter.get_name()).downstream_counts["A"] == 3
        assert metrics_of(graph).get_node_metrics(worker.get_name()).succeeded == 3

    def test_splitter_allows_empty_iterable(self) -> None:
        """空可迭代对象应产生 0 个子任务，而不是抛异常。"""

        def noop(x: int) -> int:
            return x

        splitter = TaskSplitter("S", split_identity)
        worker = TaskExecutor("A", noop)

        graph = TaskGraph("test_splitter_allows_empty_iterable")
        graph.set_nodes([splitter, worker])
        graph.connect([splitter], [worker])
        graph.run({"S": [[]]})

        # 空结果不产生任何子任务，发送计数为 0（无发送的边不再出现在计数映射中）
        assert metrics_of(graph).get_node_metrics(splitter.get_name()).downstream_counts.get("A", 0) == 0
        assert metrics_of(graph).get_node_metrics(worker.get_name()).succeeded == 0

    def test_splitter_supports_generator_input(self) -> None:
        """一次性迭代器也应能被完整拆分并继续分发。"""

        def noop(x: int) -> int:
            return x

        splitter = TaskSplitter("S", split_identity)
        worker = TaskExecutor("A", noop)

        graph = TaskGraph("test_splitter_supports_generator_input")
        graph.set_nodes([splitter, worker])
        graph.connect([splitter], [worker])
        graph.run({"S": [(i for i in [1, 2, 3])]})

        assert metrics_of(graph).get_node_metrics(splitter.get_name()).downstream_counts["A"] == 3
        assert metrics_of(graph).get_node_metrics(worker.get_name()).succeeded == 3

    def test_splitter_custom_func_transforms_items(self) -> None:
        """自定义拆分函数应能对子任务做变换后再分发。"""

        def noop(x: str) -> str:
            return x

        splitter = TaskSplitter(
            "S",
            lambda task: (item.strip() for item in task),
        )
        worker = TaskExecutor("A", noop)

        graph = TaskGraph("test_splitter_custom_func_transforms_items")
        graph.set_nodes([splitter, worker])
        graph.connect([splitter], [worker])
        graph.run({"S": [[" a ", " b ", " c "]]})

        assert metrics_of(graph).get_node_metrics(splitter.get_name()).downstream_counts["A"] == 3
        result_pairs = load_task_result_records(lifecycle_db_of(graph), "A")
        assert sorted(task for task, _ in result_pairs) == ["a", "b", "c"]


class TestTaskRouter:
    """覆盖 ``TaskRouter`` 的路由行为。"""

    def test_router_init(self) -> None:
        """TaskRouter 默认应为串行执行模式，且尚未绑定下游。"""
        router = TaskRouter("Router", lambda task: {str(task): task})
        assert router.execution_mode == "serial"
        assert list(router.yield_queue.get_target_names()) == []

    def test_router_func_returns_target_payload_map(self) -> None:
        """路由函数应返回 ``{target: payload}`` 映射。"""
        router = TaskRouter(
            "Router",
            lambda task: {"target1": task} if task == "data" else {"unknown": task},
        )
        assert router.func("data") == {"target1": "data"}

    def test_router_process_success(self) -> None:
        """路由成功后，任务应被发送到指定目标节点。"""

        def noop(x: str) -> str:
            return x

        router = TaskRouter(
            "R",
            lambda task: {"target1": task} if task == "msg1" else {"target2": task},
        )
        target1 = TaskExecutor("target1", noop)
        target2 = TaskExecutor("target2", noop)

        graph = TaskGraph("test_router_process_success")
        graph.set_nodes([router, target1, target2])
        graph.connect([router], [target1, target2])
        graph.run({"R": ["msg1", "msg2"]})

        # 每个目标节点应收到一次向下游的发送计数
        assert metrics_of(graph).get_node_metrics(router.get_name()).downstream_counts["target1"] == 1
        assert metrics_of(graph).get_node_metrics(router.get_name()).downstream_counts["target2"] == 1
        assert metrics_of(graph).get_node_metrics(target1.get_name()).succeeded == 1
        assert metrics_of(graph).get_node_metrics(target2.get_name()).succeeded == 1

    def test_router_unknown_target_fails_with_hint(self) -> None:
        """路由到未连接的目标应失败，并给出可诊断的错误信息。"""

        def noop(x: str) -> str:
            return x

        router = TaskRouter(
            "R",
            lambda task: {"connected": task} if task == "msg1" else {"ghost": task},
        )
        target = TaskExecutor("connected", noop)

        graph = TaskGraph("test_router_unknown_target_fails_with_hint")
        graph.set_nodes([router, target])
        graph.connect([router], [target])
        graph.run({"R": ["msg1", "msg2"]})

        # 已连接目标正常送达
        assert metrics_of(graph).get_node_metrics(target.get_name()).succeeded == 1
        # 未连接目标应计入失败，且错误信息包含允许的目标列表
        router_metrics = metrics_of(graph).get_node_metrics(router.get_name())
        assert router_metrics is not None
        assert router_metrics.succeeded == 1
        assert router_metrics.failed == 1
        assert router_metrics.processed == 2

        error_pairs = load_task_error_records(lifecycle_db_of(graph), "R")
        assert len(error_pairs) == 1
        task, (_error_type, error_message) = error_pairs[0]
        assert task == "msg2"
        assert "Unknown target: ghost" in error_message
        assert "connected" in error_message

    def test_router_dispatch_targets_receive_own_payload(self) -> None:
        """一次路由返回多个目标时，各下游应收到各自的载荷。"""

        def noop(x: str) -> str:
            return x

        router = TaskRouter(
            "R",
            lambda task: {f"{task}_a": f"{task}-a", f"{task}_b": f"{task}-b"},
        )
        target_a = TaskExecutor("msg1_a", noop)
        target_b = TaskExecutor("msg1_b", noop)

        graph = TaskGraph("test_router_dispatch_targets_receive_own_payload")
        graph.set_nodes([router, target_a, target_b])
        graph.connect([router], [target_a, target_b])
        graph.run({"R": ["msg1"]})

        # 下游记录的输入应为路由器给出的载荷，而不是路由器自身的输入任务
        db_path = lifecycle_db_of(graph)
        pairs_a = load_task_result_records(db_path, "msg1_a")
        pairs_b = load_task_result_records(db_path, "msg1_b")
        assert [task for task, _ in pairs_a] == ["msg1-a"]
        assert [task for task, _ in pairs_b] == ["msg1-b"]
        assert metrics_of(graph).get_node_metrics(router.get_name()).downstream_counts["msg1_a"] == 1
        assert metrics_of(graph).get_node_metrics(router.get_name()).downstream_counts["msg1_b"] == 1

    def test_router_binding_survives_mode_switch(self) -> None:
        """绑定队列应跨执行模式切换保持稳定。"""
        router = TaskRouter("Router", lambda task: {"target1": task})
        target = TaskExecutor("target1", lambda task: task)

        router.connect_to(target)
        assert set(router.yield_queue.get_target_names()) == {"target1"}
        assert target.task_queue.source_names == ["Router"]

        router.set_execution_mode("thread")

        assert set(router.yield_queue.get_target_names()) == {"target1"}
        assert target.task_queue.source_names == ["Router"]


def _patch_fast_clock(monkeypatch) -> None:
    """把资源入口的时钟替换为 0.01 秒基准周期，便于测试观察多次触发。"""
    monkeypatch.setattr(
        core_run,
        "TickClock",
        lambda interval, root, *, name="ticker": TickClock(0.01, root, name=name),
    )


class _RecordingTicker(Ticker):
    """记录命中的节拍序号。"""

    def __init__(self) -> None:
        self.seqs: list[int] = []

    def on_tick(self, event: TickEvent) -> None:
        """记录节拍序号。

        :param event: 当前节拍事件
        """
        self.seqs.append(event.seq)


class TestNodeTickers:
    def test_node_ticker_ticks_when_run_standalone(self, monkeypatch):
        """节点脱离图运行时，应自行启动时钟驱动自己的 ticker。"""
        _patch_fast_clock(monkeypatch)
        node = TaskExecutor("solo", lambda _: time.sleep(0.1))
        ticker = _RecordingTicker()
        node.add_ticker(ticker)

        node.run([1])

        assert ticker.seqs
        assert node.get_tickers().find(_RecordingTicker) is ticker
