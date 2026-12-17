import io
from contextlib import redirect_stdout

from celestialflow import PrintObserver, TaskExecutor


def raise_on_negative(x):
    """测试用函数，负数时抛出异常。"""
    if x < 0:
        raise ValueError(f"negative value: {x}")
    return x * 10


class TestPrintObserver:
    def test_print_observer(self):
        """PrintObserver 输出生命周期日志，且任务总数不重复累加"""
        observer = PrintObserver("PrintObserverTest")
        executor = TaskExecutor(
            "PrintObserverTest", raise_on_negative, execution_mode="serial"
        )
        executor.add_observer(observer)

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            executor.run([1, -1, 2])

        output = buffer.getvalue()
        assert "[PrintObserverTest] start" in output
        assert "[PrintObserverTest] finish" in output
        assert observer.total.get() == 3
        assert observer.succeeded.get() == 2
        assert observer.failed.get() == 1
