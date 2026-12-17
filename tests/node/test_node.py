"""Tests for :mod:`celestialflow.node.core_node`."""

import pytest

from celestialflow import TaskExecutor
from celestialflow.runtime.util_errors import ConfigurationError, InvalidOptionError


def add_one(x: int) -> int:
    """测试用同步加一函数。"""
    return x + 1


async def async_add_one(x: int) -> int:
    """测试用异步加一函数。"""
    return x + 1


class TestBaseTaskNodeConfig:
    """覆盖 ``BaseTaskNode`` 提供的通用配置与绑定行为。"""

    def test_node_name_identity(self) -> None:
        """节点唯一标识应直接来自 ``name``。"""
        node = TaskExecutor("MyNode", add_one)
        assert node.get_name() == "MyNode"

    def test_node_name_changes_with_name(self) -> None:
        """修改名称后，节点唯一标识应同步更新。"""
        node = TaskExecutor("OldName", add_one)

        old_name = node.get_name()
        node.set_name("NewName")

        assert old_name != node.get_name()
        assert node.get_name() == "NewName"

    def test_valid_execution_mode_serial(self) -> None:
        """支持 ``serial`` 执行模式。"""
        node = TaskExecutor("AddOneSerialExec", add_one, execution_mode="serial")
        assert node.execution_mode == "serial"

    def test_valid_execution_mode_thread(self) -> None:
        """支持 ``thread`` 执行模式。"""
        node = TaskExecutor("AddOneThreadExec", add_one, execution_mode="thread")
        assert node.execution_mode == "thread"

    def test_valid_execution_mode_async(self) -> None:
        """支持 ``async`` 执行模式。"""
        node = TaskExecutor("AddOneAsyncExec", async_add_one, execution_mode="async")
        assert node.execution_mode == "async"

    def test_invalid_execution_mode(self) -> None:
        """非法执行模式应抛出 ``InvalidOptionError``。"""
        with pytest.raises(InvalidOptionError):
            TaskExecutor("AddOneInvalidExecMode", add_one, execution_mode="invalid")

    def test_default_retry_exceptions_empty(self) -> None:
        """默认可重试异常配置为空。"""
        node = TaskExecutor("AddOneRetryDefault", add_one)

        assert node.retry_exceptions == ()
        assert node.get_retry_error_type_names() == set()

    def test_set_retry_exceptions_is_additive(self) -> None:
        """``set_retry_exceptions`` 累积可重试异常类型并映射为名称集合。"""
        node = TaskExecutor("AddOneRetryConfig", add_one)
        node.set_retry_exceptions(ValueError, RuntimeError)
        node.set_retry_exceptions(KeyError)

        assert node.get_retry_error_type_names() == {
            "ValueError",
            "RuntimeError",
            "KeyError",
        }

    def test_default_delay_func_none(self) -> None:
        """默认不配置重试延迟函数。"""
        node = TaskExecutor("AddOneDelayDefault", add_one)

        assert node.delay_func is None

    def test_delay_func_valid_and_invalid_signature(self) -> None:
        """重试延迟函数必须恰好接受一个位置参数。"""
        node = TaskExecutor("AddOneDelayConfig", add_one)

        def delay_func(fail_times: int) -> float:
            return float(fail_times)

        node.set_delay_func(delay_func)
        assert node.delay_func is delay_func

        with pytest.raises(ConfigurationError):
            node.set_delay_func(lambda: 0.0)
        with pytest.raises(ConfigurationError):
            node.set_delay_func(lambda first, second: 0.0)

        node.set_delay_func(None)
        assert node.delay_func is None

    def test_get_meta_reports_build_time_fields(self) -> None:
        """get_meta 应只含构建期元信息。"""
        node = TaskExecutor("MetaNode", add_one, execution_mode="thread", max_workers=7)

        assert node.get_meta() == {
            "class_name": "TaskExecutor",
            "execution_mode": "thread",
            "max_workers": 7,
        }

    def test_connect_to_binding_survives_execution_mode_switch(self) -> None:
        """切换执行模式不应破坏 ``connect_to`` 已建立的队列绑定。"""
        prev_node = TaskExecutor("PrevNode", add_one)
        current_node = TaskExecutor("CurrentNode", add_one)

        prev_node.connect_to(current_node)
        assert set(prev_node.yield_queue.get_target_names()) == {"CurrentNode"}
        assert current_node.task_queue.source_names == ["PrevNode"]

        current_node.set_execution_mode("thread")
        assert set(prev_node.yield_queue.get_target_names()) == {"CurrentNode"}
        assert current_node.task_queue.source_names == ["PrevNode"]


class TestBaseTaskNodeStartErrors:
    """覆盖 ``BaseTaskNode.start*`` 的异常聚合行为。"""

    def test_start_raises_exception_group_after_finish(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """同步 ``start`` 应在 finish 后统一抛出收集到的异常。"""
        node = TaskExecutor("NodeErrorGroupSync", add_one, execution_mode="serial")

        def crash_prepare() -> None:
            raise ValueError("prepare failed")

        monkeypatch.setattr(node, "_prepare_start", crash_prepare)
        monkeypatch.setattr(
            node,
            "_finish_start",
            lambda _start_perf: [RuntimeError("finish failed")],
        )

        with pytest.raises(ExceptionGroup) as exc_info:
            node.start()

        messages = [str(exception) for exception in exc_info.value.exceptions]
        assert messages == ["prepare failed", "finish failed"]

    @pytest.mark.asyncio
    async def test_start_async_raises_exception_group_after_finish(
        self,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """异步 ``start_async`` 应在 finish 后统一抛出收集到的异常。"""
        node = TaskExecutor("NodeErrorGroupAsync", async_add_one, execution_mode="async")

        def crash_prepare() -> None:
            raise ValueError("prepare failed")

        monkeypatch.setattr(node, "_prepare_start", crash_prepare)
        monkeypatch.setattr(
            node,
            "_finish_start",
            lambda _start_perf: [RuntimeError("finish failed")],
        )

        with pytest.raises(ExceptionGroup) as exc_info:
            await node.start_async()

        messages = [str(exception) for exception in exc_info.value.exceptions]
        assert messages == ["prepare failed", "finish failed"]
