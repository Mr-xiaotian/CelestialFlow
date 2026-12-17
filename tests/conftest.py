from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from dotenv import load_dotenv

from celestialflow.persist import LifecycleObserver
from celestialflow.runtime.util_types import MetricsView

load_dotenv()


def metrics_of(target: Any) -> MetricsView:
    """
    取回运行对象的指标只读视图。

    经目标对象（任务节点或任务图）的 :meth:`get_metrics` 取回指标视图，供断言读取；
    未注册指标观察者时抛出 ``AssertionError``。

    :param target: 已运行的任务节点或任务图
    :return: 目标对象上的指标只读视图
    """
    metrics = target.get_metrics()
    if metrics is None:
        raise AssertionError("metrics observer not registered on target")
    return metrics


def lifecycle_db_of(target: Any) -> Path:
    """
    取回目标对象 hub 上的生命周期数据库路径。

    :param target: 任务节点或任务图
    :return: 生命周期数据库路径
    """
    hub = (
        target.get_observers()
        if hasattr(target, "get_observers")
        else target.observers
    )
    lifecycle = hub.find(LifecycleObserver)
    if lifecycle is None or lifecycle.db_path is None:
        raise AssertionError("lifecycle observer not registered or not started")
    return lifecycle.db_path


def wait_until(
    condition: Callable[[], bool],
    *,
    timeout: float = 5.0,
    interval: float = 0.05,
    message: str = "condition was not satisfied in time",
) -> None:
    """轮询等待条件成立，统一测试中的后台线程同步写法。"""
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if condition():
            return
        time.sleep(interval)

    if condition():
        return

    pytest.fail(message)


def assert_stays_true(
    condition: Callable[[], bool],
    *,
    duration: float = 0.3,
    interval: float = 0.05,
    message: str = "condition changed unexpectedly",
) -> None:
    """在一小段时间内持续验证条件保持为真。"""
    deadline = time.perf_counter() + duration
    while time.perf_counter() < deadline:
        if not condition():
            pytest.fail(message)
        time.sleep(interval)
