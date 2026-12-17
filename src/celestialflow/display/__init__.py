# display/__init__.py
"""CelestialFlow 展示模块。

提供面向使用者的展示类观察者，用于在控制台等终端输出执行进度。
"""

from .core_print import PrintObserver

__all__ = [
    "PrintObserver",
]
