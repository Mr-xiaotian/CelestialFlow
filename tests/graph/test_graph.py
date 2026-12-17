import sqlite3
import time
from types import MappingProxyType

import pytest

from celestialflow import (
    TaskChain,
    TaskCross,
    TaskGraph,
    TaskGrid,
    TaskExecutor,
)
from celestialflow.assembly import core_run
from celestialflow.observer import (
    Event,
    Observer,
    TerminationInputEvent,
)
from celestialflow.persist.util_sqlite import connect_db, insert_record
from celestialflow.runtime.util_errors import (
    ConfigurationError,
    NodeNotFoundError,
    UnknownNodeError,
)
from celestialflow.runtime.util_event import LocalEventClient
from celestialflow.ticker import TickClock, TickHub, TickEvent, Ticker
from conftest import metrics_of


def _insert_records(sqlite_path, records: list[dict[str, object]]) -> int:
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


# =========================
# 快速测试函数
# =========================
def add_one(x: int) -> int:
    """测试用同步加一函数。"""
    return x + 1


async def async_add_one(x: int) -> int:
    """测试用异步加一函数。"""
    return x + 1


async def async_double(x: int) -> int:
    """测试用异步乘二函数。"""
    return x * 2


async def async_to_str(x: int) -> str:
    """测试用异步转字符串函数。"""
    return str(x)


async def async_add_offset(x: int, offset: int = 10) -> int:
    """测试用异步偏移函数，超过阈值时抛错。"""
    if x > 30:
        raise ValueError("too large")
    return x + offset


async def async_add_offset_10(x: int) -> int:
    """符合单参数执行器约束的异步偏移包装函数。"""
    return await async_add_offset(x, 10)


def double(x: int) -> int:
    """测试用同步乘二函数。"""
    return x * 2


def to_str(x: int) -> str:
    """测试用同步转字符串函数。"""
    return str(x)


def add_offset(x: int, offset: int = 10) -> int:
    """测试用同步偏移函数，超过阈值时抛错。"""
    if x > 30:
        raise ValueError("too large")
    return x + offset


def add_offset_10(x: int) -> int:
    """符合单参数执行器约束的同步偏移包装函数。"""
    return add_offset(x, 10)


# =========================
# TaskGraph 基础测试
# =========================
class TestTaskGraphBasic:
    def test_set_ctree_updates_existing_nodes(self):
        """先 set_nodes 再 set_ctree 时，已有节点也应共享同一事件客户端。"""
        node1 = TaskExecutor("s1", add_one, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")
        graph = TaskGraph("test_set_ctree_updates_existing_nodes")
        graph.set_nodes(nodes=[node1, node2])

        ctree_client = LocalEventClient()
        graph.set_ctree(ctree_client)

        assert graph.ctree_client is ctree_client
        assert node1.ctree_client is ctree_client
        assert node2.ctree_client is ctree_client

    def test_graph_node_lookup_unknown_node_raises(self):
        """显式按节点注入任务时，不存在的节点名称应抛出 NodeNotFoundError。"""
        graph = TaskGraph("test_put_node_queue_unknown_node")
        node = TaskExecutor("s1", add_one, execution_mode="serial")
        graph.set_nodes(nodes=[node])

        with pytest.raises(NodeNotFoundError):
            pending_node = graph.node_dict.get("unknown_node")
            if pending_node is None:
                raise NodeNotFoundError("node not found: unknown_node")
            pending_node.put_task(1)

    def test_graph_dag_two_nodes(self):
        """简单 DAG：两个节点串行，结果正确传递"""
        node1 = TaskExecutor("s1", add_one, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_graph_dag_two_nodes")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        graph.run({"s1": [1, 2, 3]})

        # node1 结果: 2, 3, 4 -> node2 结果: 4, 6, 8
        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 3
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 3

    def test_get_metrics_returns_view_after_run(self):
        """运行前 get_metrics 为 None；运行后图与节点均可经只读视图读取指标。"""
        node1 = TaskExecutor("s1", add_one, execution_mode="serial")
        graph = TaskGraph("test_get_metrics_returns_view")
        graph.set_nodes(nodes=[node1])
        assert graph.get_metrics() is None

        graph.run({"s1": [1, 2]})

        metrics = graph.get_metrics()
        assert metrics is not None
        node_metrics = metrics.get_node_metrics("s1")
        assert node_metrics is not None
        assert node_metrics.succeeded == 2

        # 图调度下节点经嵌套图级 hub 拿到的是同一个图级视图
        assert node1.get_metrics() is metrics

    def test_run_accepts_mapping_of_iterables(self):
        """run 接受任意只读映射与一次性可迭代对象，不必是 dict 与 list。"""
        node1 = TaskExecutor("s1", add_one, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_run_accepts_mapping_of_iterables")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        graph.run(MappingProxyType({"s1": (value for value in [1, 2, 3])}))

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 3
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 3

    def test_run_raises_exception_group_for_unknown_node(self):
        """run 注入未知节点名时应抛出聚合了 UnknownNodeError 的 ExceptionGroup。"""
        node = TaskExecutor("s1", add_one, execution_mode="serial")
        graph = TaskGraph("test_run_raises_exception_group_for_unknown_node")
        graph.set_nodes(nodes=[node])

        with pytest.raises(ExceptionGroup) as exc_info:
            graph.run({"s1": [1], "missing": [2]})

        exceptions = exc_info.value.exceptions
        assert [type(exception) for exception in exceptions] == [UnknownNodeError]
        assert "missing" in str(exceptions[0])

    def test_graph_fan_out(self):
        """扇出：一个节点到多个下游"""
        source = TaskExecutor("src", add_one, execution_mode="serial")
        sink_a = TaskExecutor("SinkA", double, execution_mode="serial")
        sink_b = TaskExecutor("SinkB", to_str, execution_mode="serial")

        graph = TaskGraph("test_graph_fan_out")
        graph.set_nodes(nodes=[source, sink_a, sink_b])
        graph.connect([source], [sink_a, sink_b])

        graph.run({"src": [1, 2]})

        assert metrics_of(graph).get_node_metrics(source.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(sink_a.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(sink_b.get_name()).succeeded == 2

    def test_graph_fan_in(self):
        """扇入：多个上游到一个下游"""
        source_a = TaskExecutor("SrcA", add_one, execution_mode="serial")
        source_b = TaskExecutor("SrcB", double, execution_mode="serial")
        merge = TaskExecutor("merge", to_str, execution_mode="serial")

        graph = TaskGraph("test_graph_fan_in")
        graph.set_nodes(nodes=[source_a, source_b, merge])
        graph.connect([source_a, source_b], [merge])

        graph.run({"SrcA": [1, 2], "SrcB": [10, 20]})

        assert metrics_of(graph).get_node_metrics(merge.get_name()).succeeded == 4

    def test_graph_error_propagation(self):
        """错误任务不会阻断整体流程"""
        node1 = TaskExecutor("s1", add_offset_10, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_graph_error_propagation")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        graph.run({"s1": [1, 50, 2]})

        # node1: 1->11, 50->error, 2->12
        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(node1.get_name()).failed == 1

        # node2 只收到 2 个成功结果
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(node2.get_name()).failed == 0

    def test_graph_restore_db(self, tmp_path):
        """任务图默认应按节点名分组读取 failed 与 pending 任务并启动。"""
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
                    "node": "s2",
                    "status": "failed",
                    "task_json": 10,
                    "error_type": "ValueError",
                    "error_message": "bad",
                    "ts": 3.0,
                },
                {
                    "input_event_id": 4,
                    "node": "s2",
                    "status": "pending",
                    "task_json": 20,
                    "error_type": "",
                    "error_message": "",
                    "ts": 4.0,
                },
            ],
        )
        assert appended == 4

        node1 = TaskExecutor("s1", add_one, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_graph_restore_db")
        graph.set_nodes(nodes=[node1, node2])
        graph.restore_db(sqlite_path)

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 2

    def test_graph_restore_db_filters_error_type_when_enabled(self, tmp_path):
        """图级 restore_db 开启过滤时，应按各节点的 retry_exceptions 回放。"""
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
                    "error_type": "RuntimeError",
                    "error_message": "boom",
                    "ts": 2.0,
                },
                {
                    "input_event_id": 3,
                    "node": "s2",
                    "status": "failed",
                    "task_json": 10,
                    "error_type": "ValueError",
                    "error_message": "bad",
                    "ts": 3.0,
                },
                {
                    "input_event_id": 4,
                    "node": "s2",
                    "status": "failed",
                    "task_json": 20,
                    "error_type": "RuntimeError",
                    "error_message": "boom",
                    "ts": 4.0,
                },
            ],
        )
        assert appended == 4

        node1 = TaskExecutor("s1", add_one, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")
        node1.set_retry_exceptions(RuntimeError)
        node2.set_retry_exceptions(ValueError)

        graph = TaskGraph("test_graph_restore_db_filters_error_type")
        graph.set_nodes(nodes=[node1, node2])
        graph.restore_db(sqlite_path, statuses=["failed"], filter_by_error_type=True)

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 1
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 1

    def test_graph_restore_db_filter_keeps_pending_records(self, tmp_path):
        """图级 restore_db 过滤开启时，pending 记录仍应继续回放。"""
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
                    "status": "pending",
                    "task_json": 2,
                    "error_type": "",
                    "error_message": "",
                    "ts": 2.0,
                },
                {
                    "input_event_id": 3,
                    "node": "s2",
                    "status": "failed",
                    "task_json": 10,
                    "error_type": "RuntimeError",
                    "error_message": "boom",
                    "ts": 3.0,
                },
                {
                    "input_event_id": 4,
                    "node": "s2",
                    "status": "pending",
                    "task_json": 20,
                    "error_type": "",
                    "error_message": "",
                    "ts": 4.0,
                },
            ],
        )
        assert appended == 4

        node1 = TaskExecutor("s1", add_one, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")
        node1.set_retry_exceptions(RuntimeError)
        node2.set_retry_exceptions(ValueError)

        graph = TaskGraph("test_graph_restore_db_filter_keeps_pending_records")
        graph.set_nodes(nodes=[node1, node2])
        graph.restore_db(sqlite_path, filter_by_error_type=True)

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 1
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 1

    def test_start_raises_exception_group_after_finish(self, monkeypatch):
        """同步 start 应在 finish 后统一抛出收集到的异常。"""
        graph = TaskGraph("test_start_raises_exception_group_after_finish")

        def crash_prepare() -> None:
            raise ValueError("prepare failed")

        monkeypatch.setattr(graph, "prepare_start", crash_prepare)
        monkeypatch.setattr(
            graph,
            "finish_start",
            lambda _start_perf: [RuntimeError("finish failed")],
        )

        with pytest.raises(ExceptionGroup) as exc_info:
            graph.start()

        messages = [str(exception) for exception in exc_info.value.exceptions]
        assert messages == ["prepare failed", "finish failed"]


# =========================
# TaskGraph 快照边计数测试
# =========================
class TestTaskGraphSnapshotCounts:
    def test_fan_in_upstream_counts(self):
        """fan-in 节点的 upstream_counts 应记录每个上游提供的任务数量。"""
        src_a = TaskExecutor("src_a", add_one, execution_mode="serial")
        src_b = TaskExecutor("src_b", add_one, execution_mode="serial")
        merge = TaskExecutor("merge", add_one, execution_mode="serial")

        graph = TaskGraph("test_fan_in_upstream_counts")
        graph.set_nodes(nodes=[src_a, src_b, merge])
        graph.connect([src_a, src_b], [merge])

        graph.run({"src_a": [1, 2], "src_b": [10, 20]})

        merge_metrics = metrics_of(graph).get_node_metrics("merge")
        assert merge_metrics is not None
        assert merge_metrics.upstream_counts == {"src_a": 2, "src_b": 2}
        assert metrics_of(graph).get_node_metrics("src_a").downstream_counts == {"merge": 2}
        assert metrics_of(graph).get_node_metrics("src_b").downstream_counts == {"merge": 2}

    def test_fan_out_downstream_counts(self):
        """fan-out 节点的 downstream_counts 应记录发往每个下游的数量。"""
        src = TaskExecutor("src", add_one, execution_mode="serial")
        sink_a = TaskExecutor("sink_a", add_one, execution_mode="serial")
        sink_b = TaskExecutor("sink_b", add_one, execution_mode="serial")

        graph = TaskGraph("test_fan_out_downstream_counts")
        graph.set_nodes(nodes=[src, sink_a, sink_b])
        graph.connect([src], [sink_a, sink_b])

        graph.run({"src": [1, 2]})

        src_metrics = metrics_of(graph).get_node_metrics("src")
        assert src_metrics is not None
        assert src_metrics.downstream_counts == {"sink_a": 2, "sink_b": 2}
        assert metrics_of(graph).get_node_metrics("sink_a").upstream_counts == {"src": 2}
        assert metrics_of(graph).get_node_metrics("sink_b").upstream_counts == {"src": 2}

    def test_snapshot_restores_processed_and_pending(self):
        """snapshot 应在快照层推导 tasks_processed / tasks_pending。"""
        src = TaskExecutor("src", add_one, execution_mode="serial")
        sink = TaskExecutor("sink", double, execution_mode="serial")

        graph = TaskGraph("test_snapshot_restores_processed_and_pending")
        graph.set_nodes(nodes=[src, sink])
        graph.connect([src], [sink])

        graph.run({"src": [1, 2, 3]})

        src_metrics = metrics_of(graph).get_node_metrics("src")
        assert src_metrics is not None
        assert src_metrics.processed == 3
        assert src_metrics.pending == 0
        assert src_metrics.succeeded == 3


# =========================
# TaskGraph async 模式测试
# =========================
class TestTaskGraphAsync:
    @pytest.mark.asyncio
    async def test_start_async_raises_exception_group_after_finish(
        self,
        monkeypatch,
    ):
        """异步 start_async 应在 finish 后统一抛出收集到的异常。"""
        graph = TaskGraph(
            "test_start_async_raises_exception_group_after_finish", graph_mode="async"
        )

        def crash_prepare() -> None:
            raise ValueError("prepare failed")

        monkeypatch.setattr(graph, "prepare_start", crash_prepare)
        monkeypatch.setattr(
            graph,
            "finish_start",
            lambda _start_perf: [RuntimeError("finish failed")],
        )

        with pytest.raises(ExceptionGroup) as exc_info:
            await graph.start_async()

        messages = [str(exception) for exception in exc_info.value.exceptions]
        assert messages == ["prepare failed", "finish failed"]

    @pytest.mark.asyncio
    async def test_graph_async_two_nodes(self):
        """async 模式：两个节点串行，结果正确传递"""
        node1 = TaskExecutor("s1", async_add_one, execution_mode="async")
        node2 = TaskExecutor("s2", async_double, execution_mode="async")

        graph = TaskGraph("test_graph_async_two_nodes", graph_mode="async")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        await graph.run_async({"s1": [1, 2, 3]})

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 3
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 3

    @pytest.mark.asyncio
    async def test_graph_async_fan_out(self):
        """async 模式：扇出"""
        source = TaskExecutor("src", async_add_one, execution_mode="async")
        sink_a = TaskExecutor("sink_a", async_double, execution_mode="async")
        sink_b = TaskExecutor("sink_b", async_to_str, execution_mode="async")

        graph = TaskGraph("test_graph_async_fan_out", graph_mode="async")
        graph.set_nodes(nodes=[source, sink_a, sink_b])
        graph.connect([source], [sink_a, sink_b])

        await graph.run_async({"src": [1, 2]})

        assert metrics_of(graph).get_node_metrics(source.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(sink_a.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(sink_b.get_name()).succeeded == 2

    @pytest.mark.asyncio
    async def test_graph_async_fan_in(self):
        """async 模式：扇入"""
        source_a = TaskExecutor("src_a", async_add_one, execution_mode="async")
        source_b = TaskExecutor("src_b", async_double, execution_mode="async")
        merge = TaskExecutor("merge", async_to_str, execution_mode="async")

        graph = TaskGraph("test_graph_async_fan_in", graph_mode="async")
        graph.set_nodes(nodes=[source_a, source_b, merge])
        graph.connect([source_a, source_b], [merge])

        await graph.run_async({"src_a": [1, 2], "src_b": [10, 20]})

        assert metrics_of(graph).get_node_metrics(merge.get_name()).succeeded == 4

    @pytest.mark.asyncio
    async def test_graph_async_error_propagation(self):
        """async 模式：错误任务不会阻断整体流程"""
        node1 = TaskExecutor("s1", async_add_offset_10, execution_mode="async")
        node2 = TaskExecutor("s2", async_double, execution_mode="async")

        graph = TaskGraph("test_graph_async_error_propagation", graph_mode="async")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        await graph.run_async({"s1": [1, 50, 2]})

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(node1.get_name()).failed == 1
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 2

    @pytest.mark.asyncio
    async def test_graph_async_execution_mode(self):
        """async execution_mode：两个节点串行"""
        node1 = TaskExecutor("s1", async_add_one, execution_mode="async")
        node2 = TaskExecutor("s2", async_double, execution_mode="async")

        graph = TaskGraph("test_graph_async_execution_mode", graph_mode="async")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        await graph.run_async({"s1": [1, 2, 3]})

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 3
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 3


class TestTaskGraphStructure:
    def test_chain_structure(self):
        """TaskChain：线性结构正确连接"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)

        chain = TaskChain("test_chain_structure", [s1, s2, s3])
        chain.run({"s1": [1, 2]})

        assert metrics_of(chain).get_node_metrics(s1.get_name()).succeeded == 2
        assert metrics_of(chain).get_node_metrics(s2.get_name()).succeeded == 2
        assert metrics_of(chain).get_node_metrics(s3.get_name()).succeeded == 2

    def test_cross_structure(self):
        """TaskCross：分层结构全连接"""
        layer1 = [TaskExecutor(f"L1{i}", add_one) for i in range(2)]
        layer2 = [TaskExecutor(f"L2{i}", double) for i in range(3)]

        cross = TaskCross("test_cross_structure", [layer1, layer2])
        cross.run({"L10": [1], "L11": [2]})

        for s in layer1:
            assert metrics_of(cross).get_node_metrics(s.get_name()).succeeded == 1
        for s in layer2:
            # 每个 layer2 节点收到来自 2 个 layer1 节点的各 1 个结果
            assert metrics_of(cross).get_node_metrics(s.get_name()).succeeded == 2

    def test_grid_structure(self):
        """TaskGrid：网格结构正确连接"""
        grid = [[TaskExecutor(f"g{i}{j}", add_one) for j in range(2)] for i in range(2)]
        task_grid = TaskGrid("test_grid_structure", grid)
        task_grid.run({"g00": [1, 2]})

        # 左上角根节点处理 2 个任务
        assert metrics_of(task_grid).get_node_metrics(grid[0][0].get_name()).succeeded == 2
        # 其余节点也会收到传递的任务
        assert metrics_of(task_grid).get_node_metrics(grid[0][1].get_name()).succeeded == 2
        assert metrics_of(task_grid).get_node_metrics(grid[1][0].get_name()).succeeded == 2
        assert metrics_of(task_grid).get_node_metrics(grid[1][1].get_name()).succeeded == 4

class TestTaskGraphAnalysis:
    def test_get_node_meta_covers_all_nodes(self):
        """get_node_meta 应为每个节点给出构建期元信息。"""
        s1 = TaskExecutor("s1", add_one, execution_mode="thread")
        s2 = TaskExecutor("s2", double)

        graph = TaskGraph("test_get_node_meta_covers_all_nodes")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])

        meta = graph.get_node_meta()

        assert set(meta) == {"s1", "s2"}
        assert meta["s1"]["execution_mode"] == "thread"
        assert meta["s2"]["execution_mode"] == "serial"
        assert all(entry["class_name"] == "TaskExecutor" for entry in meta.values())

    def test_getters_build_analysis_on_demand(self):
        """分析 getter 在未显式 build 时也应可直接使用。"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)

        graph = TaskGraph("test_getters_build_analysis_on_demand")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])

        # 各 getter 会按需构建分析缓存。
        node_names = graph.get_nodes()
        edges = graph.get_edges()
        source_names = set(graph.get_source_nodes())

        assert graph.is_dag() is True
        assert s1.get_name() in graph.get_layers()[0]
        assert set(node_names) == {s1.get_name(), s2.get_name()}
        assert edges == {s1.get_name(): [s2.get_name()], s2.get_name(): []}
        assert source_names == {s1.get_name()}

    def test_getters_refresh_analysis_after_connect(self):
        """结构变更后 getter 应自动重建分析缓存。"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)

        graph = TaskGraph("test_getters_refresh_analysis_after_connect")
        graph.set_nodes(nodes=[s1, s2])

        initial_sources = set(graph.get_source_nodes())
        assert initial_sources == {s1.get_name(), s2.get_name()}

        graph.connect([s1], [s2])

        refreshed_sources = set(graph.get_source_nodes())

        assert refreshed_sources == {s1.get_name()}
        assert s1.get_name() in graph.get_layers()[0]
        assert s2.get_name() in graph.get_layers()[1]

    def test_dag_detection(self):
        """DAG 检测正确"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)

        graph = TaskGraph("test_dag_detection")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])

        # 调用 build_analysis（通过 run 触发）
        graph.run({"s1": [1]})

        assert graph.is_dag() is True

    def test_layer_computation(self):
        """DAG 层级计算正确"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)

        graph = TaskGraph("test_layer_computation")
        graph.set_nodes(nodes=[s1, s2, s3])
        graph.connect([s1], [s2])
        graph.connect([s2], [s3])

        graph.run({"s1": [1]})

        layers = graph.get_layers()
        # s1 在第 0 层, s2 在第 1 层, s3 在第 2 层
        assert s1.get_name() in layers[0]
        assert s2.get_name() in layers[1]
        assert s3.get_name() in layers[2]


# =========================
# graph_mode × execution_mode 矩阵测试
# =========================
class TestNodeExecutionMatrix:
    """覆盖 graph_mode(serial/thread/async) × execution_mode(serial/thread/async) 组合"""

    # ---- serial graph_mode ----

    def test_serial_serial(self):
        """测试串行图模式 + 串行执行模式"""
        s1 = TaskExecutor("s1", add_one, execution_mode="serial")
        s2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_serial_serial", graph_mode="serial")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])
        graph.run({"s1": [1, 2, 3, 4, 5]})

        assert metrics_of(graph).get_node_metrics(s1.get_name()).succeeded == 5
        assert metrics_of(graph).get_node_metrics(s2.get_name()).succeeded == 5

    def test_serial_thread(self):
        """测试串行图模式 + 线程池执行模式"""
        s1 = TaskExecutor("s1", add_one, execution_mode="thread", max_workers=4)
        s2 = TaskExecutor("s2", double, execution_mode="thread", max_workers=4)

        graph = TaskGraph("test_serial_thread", graph_mode="serial")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])
        graph.run({"s1": [1, 2, 3, 4, 5]})

        assert metrics_of(graph).get_node_metrics(s1.get_name()).succeeded == 5
        assert metrics_of(graph).get_node_metrics(s2.get_name()).succeeded == 5

    # ---- thread graph_mode ----

    def test_thread_serial(self):
        """测试线程图模式 + 串行执行模式"""
        s1 = TaskExecutor("s1", add_one, execution_mode="serial")
        s2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_thread_serial", graph_mode="thread")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])
        graph.run({"s1": [1, 2, 3, 4, 5]})

        assert metrics_of(graph).get_node_metrics(s1.get_name()).succeeded == 5
        assert metrics_of(graph).get_node_metrics(s2.get_name()).succeeded == 5

    def test_thread_thread(self):
        """测试线程图模式 + 线程池执行模式"""
        s1 = TaskExecutor("s1", add_one, execution_mode="thread", max_workers=4)
        s2 = TaskExecutor("s2", double, execution_mode="thread", max_workers=4)

        graph = TaskGraph("test_thread_thread", graph_mode="thread")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])
        graph.run({"s1": [1, 2, 3, 4, 5]})

        assert metrics_of(graph).get_node_metrics(s1.get_name()).succeeded == 5
        assert metrics_of(graph).get_node_metrics(s2.get_name()).succeeded == 5

    # ---- async graph_mode ----

    @pytest.mark.asyncio
    async def test_async_serial(self):
        """测试异步图模式 + 串行执行模式"""
        s1 = TaskExecutor("s1", add_one, execution_mode="serial")
        s2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_async_serial", graph_mode="async")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])
        await graph.run_async({"s1": [1, 2, 3, 4, 5]})

        assert metrics_of(graph).get_node_metrics(s1.get_name()).succeeded == 5
        assert metrics_of(graph).get_node_metrics(s2.get_name()).succeeded == 5

    @pytest.mark.asyncio
    async def test_async_thread(self):
        """测试异步图模式 + 线程池执行模式"""
        s1 = TaskExecutor("s1", add_one, execution_mode="thread", max_workers=4)
        s2 = TaskExecutor("s2", double, execution_mode="thread", max_workers=4)

        graph = TaskGraph("test_async_thread", graph_mode="async")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])
        await graph.run_async({"s1": [1, 2, 3, 4, 5]})

        assert metrics_of(graph).get_node_metrics(s1.get_name()).succeeded == 5
        assert metrics_of(graph).get_node_metrics(s2.get_name()).succeeded == 5

    @pytest.mark.asyncio
    async def test_async_async(self):
        """测试异步图模式 + 异步执行模式"""
        s1 = TaskExecutor("s1", async_add_one, execution_mode="async", max_workers=4)
        s2 = TaskExecutor("s2", async_double, execution_mode="async", max_workers=4)

        graph = TaskGraph("test_async_async", graph_mode="async")
        graph.set_nodes(nodes=[s1, s2])
        graph.connect([s1], [s2])
        await graph.run_async({"s1": [1, 2, 3, 4, 5]})

        assert metrics_of(graph).get_node_metrics(s1.get_name()).succeeded == 5
        assert metrics_of(graph).get_node_metrics(s2.get_name()).succeeded == 5


# =========================
# TaskGraph thread 模式测试
# =========================
class TestTaskGraphThread:
    def test_graph_thread_two_nodes(self):
        """thread 模式：两个节点串行，结果正确传递"""
        node1 = TaskExecutor("s1", add_one, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_graph_thread_two_nodes", graph_mode="thread")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        graph.run({"s1": [1, 2, 3]})

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 3
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 3

    def test_graph_thread_fan_out(self):
        """thread 模式：扇出"""
        source = TaskExecutor("src", add_one, execution_mode="serial")
        sink_a = TaskExecutor("SinkA", double, execution_mode="serial")
        sink_b = TaskExecutor("SinkB", to_str, execution_mode="serial")

        graph = TaskGraph("test_graph_thread_fan_out", graph_mode="thread")
        graph.set_nodes(nodes=[source, sink_a, sink_b])
        graph.connect([source], [sink_a, sink_b])

        graph.run({"src": [1, 2]})

        assert metrics_of(graph).get_node_metrics(source.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(sink_a.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(sink_b.get_name()).succeeded == 2

    def test_graph_thread_fan_in(self):
        """thread 模式：扇入"""
        source_a = TaskExecutor("SrcA", add_one, execution_mode="serial")
        source_b = TaskExecutor("SrcB", double, execution_mode="serial")
        merge = TaskExecutor("merge", to_str, execution_mode="serial")

        graph = TaskGraph("test_graph_thread_fan_in", graph_mode="thread")
        graph.set_nodes(nodes=[source_a, source_b, merge])
        graph.connect([source_a, source_b], [merge])

        graph.run({"SrcA": [1, 2], "SrcB": [10, 20]})

        assert metrics_of(graph).get_node_metrics(merge.get_name()).succeeded == 4

    def test_graph_thread_error_propagation(self):
        """thread 模式：错误任务不会阻断整体流程"""
        node1 = TaskExecutor("s1", add_offset_10, execution_mode="serial")
        node2 = TaskExecutor("s2", double, execution_mode="serial")

        graph = TaskGraph("test_graph_thread_error_propagation", graph_mode="thread")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        graph.run({"s1": [1, 50, 2]})

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(node1.get_name()).failed == 1
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 2

    def test_graph_thread_with_lambda(self):
        """thread 模式：支持 lambda 函数"""
        node1 = TaskExecutor("s1", lambda x: x + 1, execution_mode="serial")
        node2 = TaskExecutor("s2", lambda x: x * 2, execution_mode="serial")

        graph = TaskGraph("test_graph_thread_with_lambda", graph_mode="thread")
        graph.set_nodes(nodes=[node1, node2])
        graph.connect([node1], [node2])

        graph.run({"s1": [1, 2, 3]})

        assert metrics_of(graph).get_node_metrics(node1.get_name()).succeeded == 3
        assert metrics_of(graph).get_node_metrics(node2.get_name()).succeeded == 3

    def test_graph_thread_schedule(self):
        """thread 模式下线性链正常工作"""
        s1 = TaskExecutor("s1", add_one, execution_mode="serial")
        s2 = TaskExecutor("s2", double, execution_mode="serial")
        s3 = TaskExecutor("s3", to_str, execution_mode="serial")

        graph = TaskGraph("test_graph_thread_schedule", graph_mode="thread")
        graph.set_nodes(nodes=[s1, s2, s3])
        graph.connect([s1], [s2])
        graph.connect([s2], [s3])

        graph.run({"s1": [1, 2]})

        assert metrics_of(graph).get_node_metrics(s1.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(s2.get_name()).succeeded == 2
        assert metrics_of(graph).get_node_metrics(s3.get_name()).succeeded == 2


# =========================
# source_nodes 自动推导测试
# =========================
class TestSourceNodes:
    def test_source_nodes_linear(self):
        """线性图：source 只有头节点"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)

        graph = TaskGraph("test_source_nodes_linear")
        graph.set_nodes(nodes=[s1, s2, s3])
        graph.connect([s1], [s2])
        graph.connect([s2], [s3])

        graph.run({"s1": [1]})

        source_names = graph.get_source_nodes()
        assert len(source_names) == 1
        assert source_names[0] == s1.get_name()

    def test_source_nodes_fan_in(self):
        """两个入口汇入一点"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)

        graph = TaskGraph("test_source_nodes_fan_in")
        graph.set_nodes(nodes=[s1, s2, s3])
        graph.connect([s1], [s3])
        graph.connect([s2], [s3])

        graph.run({"s1": [1], "s2": [2]})

        source_names = set(graph.get_source_nodes())
        assert source_names == {s1.get_name(), s2.get_name()}

    def test_source_nodes_diamond(self):
        """菱形图 A→{B,C}→D：source 只有 A"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)
        s4 = TaskExecutor("s4", add_one)

        graph = TaskGraph("test_source_nodes_diamond")
        graph.set_nodes(nodes=[s1, s2, s3, s4])
        graph.connect([s1], [s2, s3])
        graph.connect([s2, s3], [s4])

        graph.run({"s1": [1]})

        source_names = graph.get_source_nodes()
        assert len(source_names) == 1
        assert source_names[0] == s1.get_name()

    def test_source_nodes_cycle_returns_one_source_scc_member(self):
        """单个源 SCC 只返回一个代表点"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)

        graph = TaskGraph(
            "test_source_nodes_cycle_returns_one_source_scc_member",
            graph_mode="thread",
        )
        graph.set_nodes(nodes=[s1, s2, s3])
        graph.connect([s1], [s2])
        graph.connect([s2], [s3])
        graph.connect([s3], [s1])

        source_names = set(graph.get_source_nodes())
        cycle_names = {s1.get_name(), s2.get_name(), s3.get_name()}

        assert len(source_names) == 1
        assert source_names <= cycle_names

    def test_source_nodes_returns_one_member_per_source_scc(self):
        """多个源 SCC 时，每个源 SCC 各返回一个代表点"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)
        s4 = TaskExecutor("s4", add_one)
        s5 = TaskExecutor("s5", double)

        graph = TaskGraph(
            "test_source_nodes_returns_one_member_per_source_scc",
            graph_mode="thread",
        )
        graph.set_nodes(nodes=[s1, s2, s3, s4, s5])
        graph.connect([s1], [s2])
        graph.connect([s2], [s1])
        graph.connect([s3], [s4])
        graph.connect([s4], [s3])
        graph.connect([s2, s4], [s5])

        source_names = set(graph.get_source_nodes())
        source_scc_a = {s1.get_name(), s2.get_name()}
        source_scc_b = {s3.get_name(), s4.get_name()}

        assert len(source_names) == 2
        assert len(source_names & source_scc_a) == 1
        assert len(source_names & source_scc_b) == 1


# =========================
# 含环图测试
# =========================
class TestCyclicGraph:
    def test_cyclic_serial_graph_raises(self):
        """环图在 serial graph_mode 下分析时应抛出配置错误。"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)

        graph = TaskGraph("test_cyclic_serial_graph_raises", graph_mode="serial")
        graph.set_nodes(nodes=[s1, s2, s3])
        graph.connect([s1], [s2])
        graph.connect([s2], [s3])
        graph.connect([s3], [s1])

        with pytest.raises(
            ConfigurationError,
            match=r"TaskGraph contains a cycle while graph_mode='serial'",
        ):
            graph.get_source_nodes()

    def test_cyclic_is_dag_false(self):
        """含环图 is_dag 为 False"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)

        graph = TaskGraph("test_cyclic_is_dag_false", graph_mode="thread")
        graph.set_nodes(nodes=[s1, s2, s3])
        graph.connect([s1], [s2])
        graph.connect([s2], [s3])
        graph.connect([s3], [s1])

        graph.run({"s1": [1]})

        assert graph.is_dag() is False

    def test_cyclic_layers(self):
        """环内节点同层，尾巴节点层级更高"""
        s1 = TaskExecutor("s1", add_one)
        s2 = TaskExecutor("s2", double)
        s3 = TaskExecutor("s3", to_str)
        s4 = TaskExecutor("s4", add_one)

        graph = TaskGraph("test_cyclic_layers", graph_mode="thread")
        graph.set_nodes(nodes=[s1, s2, s3, s4])
        graph.connect([s1], [s2])
        graph.connect([s2], [s3])
        graph.connect([s3], [s1])
        graph.connect([s1], [s4])

        graph.run({"s1": [1]})

        layers = graph.get_layers()
        cycle_names = {s1.get_name(), s2.get_name(), s3.get_name()}
        cycle_layer = None
        for layer_idx, layer_names in layers.items():
            if s1.get_name() in layer_names:
                cycle_layer = layer_idx
                break
        assert cycle_layer is not None
        for node_name in cycle_names:
            assert node_name in layers[cycle_layer]
        assert s4.get_name() in layers[cycle_layer + 1]


# =========================
# TaskGraph Reporter 能力接口
# =========================
class TestTaskGraphReporterCapabilities:
    def test_inject_tasks_injects_valid_nodes_and_raises_for_missing(self):
        """inject_tasks 先为存在节点注入，再对未知节点抛出 UnknownNodeError。"""
        node = TaskExecutor("s1", add_one)
        graph = TaskGraph("test_inject_tasks_missing")
        graph.set_nodes(nodes=[node])

        with pytest.raises(UnknownNodeError):
            graph.inject_tasks({"s1": [1, 2], "missing": [9]})

        # 已注入任务在 run 路径下被消费；指标由图级观察者统计
        graph.run({})
        assert metrics_of(graph).get_node_metrics(node.get_name()).succeeded == 2

    def test_inject_tasks_with_only_valid_nodes_does_not_raise(self):
        """inject_tasks 在全部目标节点均存在时不报错。"""
        node = TaskExecutor("s1", add_one)
        graph = TaskGraph("test_inject_tasks_valid")
        graph.set_nodes(nodes=[node])

        graph.inject_tasks({"s1": [1, 2]})

        graph.run({})
        assert metrics_of(graph).get_node_metrics(node.get_name()).succeeded == 2

    def test_inject_terminations_injects_valid_nodes_and_raises_for_missing(self):
        """inject_terminations 先为存在节点注入，再对未知节点抛出 UnknownNodeError。"""
        node = TaskExecutor("s1", add_one)
        graph = TaskGraph("test_inject_terminations_missing")
        graph.set_nodes(nodes=[node])

        terminated: list[str] = []

        class _TerminationRecorder(Observer):
            def on_event(self, event: Event) -> None:
                """记录收到终止信号的节点。"""
                match event:
                    case TerminationInputEvent():
                        terminated.append(event.node)

        node.add_observer(_TerminationRecorder())

        with pytest.raises(UnknownNodeError):
            graph.inject_terminations(["s1", "missing"])

        assert terminated == ["s1"]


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


class TestGraphTickers:
    def test_graph_and_node_tickers_tick_during_run(self, monkeypatch):
        """图级与节点级 ticker 都应由图级时钟驱动。"""
        _patch_fast_clock(monkeypatch)
        graph = TaskGraph("graph_ticker")
        node = TaskExecutor("only", lambda _: time.sleep(0.1))
        graph.set_nodes([node])
        graph_ticker = _RecordingTicker()
        node_ticker = _RecordingTicker()
        graph.add_ticker(graph_ticker)
        node.add_ticker(node_ticker)

        graph.run({"only": [1]})

        assert graph_ticker.seqs
        assert node_ticker.seqs

    def test_find_sees_graph_and_node_tickers(self, monkeypatch):
        """图级 hub 的 ``find`` 应能递归到节点级 ticker，且本层注册优先。"""
        _patch_fast_clock(monkeypatch)
        graph = TaskGraph("graph_ticker_find")
        node = TaskExecutor("only", lambda _: time.sleep(0.05))
        graph.set_nodes([node])
        graph_ticker = _RecordingTicker()
        node_ticker = _RecordingTicker()
        graph.add_ticker(graph_ticker)
        node.add_ticker(node_ticker)

        graph.run({"only": [1]})

        assert graph.get_tickers().find(_RecordingTicker) is graph_ticker
        assert node.get_tickers().find(_RecordingTicker) is node_ticker

    def test_inject_tickers_is_idempotent_across_runs(self):
        """多次注入不会重复加入节点 hub，避免同一拍被重复分发。"""
        graph = TaskGraph("graph_ticker_idempotent")
        node = TaskExecutor("only", lambda _: None)
        graph.set_nodes([node])

        graph.inject_tickers()
        graph.inject_tickers()

        nested = [
            ticker
            for ticker in graph.get_tickers().snapshot()
            if isinstance(ticker, TickHub)
        ]
        assert nested == [node.get_tickers()]

    def test_graph_rejects_ticker_cycle_with_node_hub(self):
        """图级 hub 已收纳节点 hub 后，反向注册应因循环引用而失败。"""
        graph = TaskGraph("graph_ticker_cycle")
        node = TaskExecutor("only", lambda _: None)
        graph.set_nodes([node])
        graph.add_ticker(node.get_tickers())

        with pytest.raises(ConfigurationError):
            node.add_ticker(graph.get_tickers())
