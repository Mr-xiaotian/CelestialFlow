# display/core_print.py
from threading import Lock

from ..observer import (
    Event,
    NodeEndEvent,
    NodeStartEvent,
    Observer,
    TaskFailEvent,
    TaskInputEvent,
    TaskSkipEvent,
    TaskSuccessEvent,
)


class PrintObserver(Observer):
    """基于标准输出的观察者，将任务执行进度通过 ``print`` 输出到控制台。

    所有计数器均在实例内部 ``Lock`` 保护下读写，在 thread / async 执行模式下可安全调用。

    注意：``total`` 统计所有进入当前节点的任务，包含外部注入与上游下发的任务。
    """

    def __init__(self, name: str) -> None:
        """
        初始化输出观察者，将所有计数器置零

        :param name: 输出前缀，用于区分不同节点的观察者
        """
        self._lock = Lock()

        self.total = 0
        self.succeeded = 0
        self.failed = 0
        self._skipped = 0

        self._name: str = name

    def on_event(self, event: Event) -> None:
        """
        接收并处理观测事件，按事件类型更新计数并打印进度。

        节点启动时 ``total`` 已包含启动前注入的任务数。

        :param event: 任意观测事件
        """
        match event:
            case NodeStartEvent():
                with self._lock:
                    print(f"[{self._name}] start total={self.total}")
            case NodeEndEvent():
                with self._lock:
                    print(
                        f"[{self._name}] finish "
                        f"total={self.total}, skipped={self._skipped}, "
                        f"succeeded={self.succeeded}, failed={self.failed}"
                    )
            case TaskInputEvent():
                with self._lock:
                    self.total += 1
                    print(f"[{self._name}] total={self.total}(+1)")
            case TaskSkipEvent():
                with self._lock:
                    self._skipped += 1
                    print(
                        f"[{self._name}] skipped={self._skipped}(+1), "
                        f"total={self.total}"
                    )
            case TaskSuccessEvent():
                with self._lock:
                    self.succeeded += 1
                    print(
                        f"[{self._name}] succeeded={self.succeeded}(+1), "
                        f"total={self.total}"
                    )
            case TaskFailEvent():
                with self._lock:
                    self.failed += 1
                    print(
                        f"[{self._name}] failed={self.failed}(+1), "
                        f"total={self.total}"
                    )
            case _:
                pass
