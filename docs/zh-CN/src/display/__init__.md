# src/celestialflow/display/__init__.py

> 📅 最后更新日期: 2026/12/18

`display` 是 CelestialFlow 的**展示模块**，提供面向使用者的展示类观察者，用于在控制台等终端输出任务执行进度。

模块只有一个子模块 `core_print.py`，包级 `__all__` 完整导出如下：

```python
__all__ = [
    "PrintObserver",
]
```

## 导出符号

| 导出符号 | 来源 | 说明 |
|---------|------|------|
| `PrintObserver` | `core_print.py` | 基于 `print` 的控制台观察者，按事件输出节点进度与计数统计 |

> `PrintObserver` 已从 `celestialflow.observer` 迁移到本模块，`celestialflow.observer` 不再导出它。顶层包 `celestialflow/__init__.py` 会再导出 `PrintObserver`，因此也可以直接 `from celestialflow import PrintObserver`。

## 文件说明

| 文件 | 重点内容 |
|------|---------|
| [`core_print.py`](./core_print.md) | `PrintObserver` 的构造参数、计数器属性、事件输出格式与线程安全说明 |

## 使用示例

### 从 `celestialflow.display` 导入

```python
from celestialflow.display import PrintObserver
from celestialflow.node import TaskExecutor


def double(x: int) -> int:
    return x * 2


executor = TaskExecutor("Doubler", double, execution_mode="serial")
executor.add_observer(PrintObserver("Doubler"))
executor.run([1, 2, 3])
```

控制台输出形如：

```text
[Doubler] total=1(+1)
[Doubler] total=2(+1)
[Doubler] total=3(+1)
[Doubler] start total=3
[Doubler] succeeded=1(+1), total=3
[Doubler] succeeded=2(+1), total=3
[Doubler] succeeded=3(+1), total=3
[Doubler] finish total=3, skipped=0, succeeded=3, failed=0
```

### 从顶层包导入

```python
from celestialflow import PrintObserver

observer = PrintObserver("Demo")
print(observer.total, observer.succeeded, observer.failed)  # 0 0 0
```
