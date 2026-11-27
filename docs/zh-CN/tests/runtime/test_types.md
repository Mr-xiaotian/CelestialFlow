# tests/runtime/test_types.py

> 📅 最后更新日期: 2026/11/26

## 作用
验证 `celestialflow.runtime.util_types` 中的值对象、上下文管理器、可选加锁值包装器、生命周期状态枚举与事件常量，确保它们在运行时被各类节点/队列正确使用。

## 核心测试对象
- `TerminationSignal`: 终止哨兵，携带 `id` 与 `source`。
- `TerminationIdPool`: 终止信号 ID 池。
- `NoOpContext`: 空上下文管理器，可用于关闭加锁。
- `ValueWrapper`: 线程安全计数器包装，可自建锁、复用外部锁或传入 `NoOpContext` 关闭加锁。
- `NodeStatus`: 生命周期状态 `IntEnum`。
- `CTreeEvent`: 事件名称常量集合，当前包含 `task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge`。

## 测试覆盖矩阵

| 测试类 | 用例数 | 覆盖目标 |
|--------|--------|---------|
| `TestUtilTypes` | 22 | `TerminationSignal`（3）、`TerminationIdPool`（3）、`NoOpContext`（3）、`ValueWrapper`（8）、`NodeStatus`（3）、`CTreeEvent`（2） |

### 分组明细

| 分组 | 用例数 | 覆盖点 |
|------|--------|--------|
| `TerminationSignal` | 3 | 默认参数、自定义参数、仅部分关键字参数 |
| `TerminationIdPool` | 3 | 非空列表、空列表边界、单元素列表 |
| `NoOpContext` | 3 | `with` 语句进出、异常透传、直接调用 `__enter__` / `__exit__` |
| `ValueWrapper` | 8 | 基本读写、带锁读写、锁上下文、`get_lock` 返回外部锁/自建锁/`NoOpContext`、自建锁实例独立、负数值 |
| `NodeStatus` | 3 | 枚举值、`IntEnum` 与整数比较、成员数量 |
| `CTreeEvent` | 2 | 任务相关常量、终止相关常量 |

## 覆盖点
- `TerminationSignal` / `TerminationIdPool` 的构造语义。
- `NoOpContext` 的上下文管理行为与异常透传。
- `ValueWrapper` 在带锁、复用锁与关闭加锁三种模式下的读写语义。
- `NodeStatus`、`CTreeEvent` 的枚举值。

## 关键场景
- `TerminationSignal` 默认 `id == -1`、`source == "input"`；支持 `_id`/`source` 部分关键字构造。
- `ValueWrapper.get_lock()` 在传入 `Lock` 时返回该锁，不传时返回自建真实锁，显式传入 `NoOpContext` 时返回该实例（读写不加锁）。
- 每个 `ValueWrapper` 自建的锁互相独立，不跨实例共享。
- `ValueWrapper.add()` / `get()` 在持锁下修改/读取值，测试通过 `with v.get_lock()` 手动进入锁上下文验证语义。
- `NodeStatus` 为 `IntEnum`，可与整数比较，成员数为 3。
- `CTreeEvent` 任务常量包含 `TASK_INPUT`、`TASK_SUCCESS`、`TASK_ERROR`、`TASK_RETRY`、`TASK_SKIP`，终止常量包含 `TERMINATION_INPUT`、`TERMINATION_MERGE`。

## 运行方式

```bash
uv run pytest tests/runtime/test_types.py -v
uv run pytest tests/runtime/test_types.py -k "value_wrapper or noop" -v
uv run pytest tests/runtime/test_types.py -k "termination" -v
```

## 注意事项
- 测试代码位于 `tests/runtime/test_types.py`，对应实现位于 `src/celestialflow/runtime/util_types.py`。
- `CTreeEvent` 的断言使用完整事件名（`TASK_RETRY == "task.retry"`），不依赖前缀常量；`TASK_SKIP` 也在同一用例中断言。
- 本文件未覆盖同模块的 `NodeMetrics` 与 `MetricsView`（`NodeMetrics` 在 `tests/reporter/test_snapshot.py` 中构造使用）。
- `test_value_wrapper_defaults_to_real_lock` 通过 `type(threading.Lock())` 做 `isinstance` 判断，以兼容旧版 Python 中 `threading.Lock` 为工厂函数的情况。