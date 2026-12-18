# tests/runtime/test_types.py

> 📅 最后更新日期: 2026/12/18

## 作用
验证 `celestialflow.runtime.util_types` 中的值对象、生命周期状态枚举与事件常量，确保它们在运行时被各类节点/队列正确使用。

## 核心测试对象
- `TerminationSignal`: 终止哨兵，携带 `id` 与 `source`。
- `TerminationIdPool`: 终止信号 ID 池。
- `NodeStatus`: 生命周期状态 `IntEnum`。
- `CTreeEvent`: 事件名称常量集合，当前包含 `task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge`。

## 测试覆盖矩阵

| 测试类 | 用例数 | 覆盖目标 |
|--------|--------|---------|
| `TestUtilTypes` | 11 | `TerminationSignal`（3）、`TerminationIdPool`（3）、`NodeStatus`（3）、`CTreeEvent`（2） |

### 分组明细

| 分组 | 用例数 | 覆盖点 |
|------|--------|--------|
| `TerminationSignal` | 3 | 默认参数、自定义参数、仅部分关键字参数 |
| `TerminationIdPool` | 3 | 非空列表、空列表边界、单元素列表 |
| `NodeStatus` | 3 | 枚举值、`IntEnum` 与整数比较、成员数量 |
| `CTreeEvent` | 2 | 任务相关常量、终止相关常量 |

## 覆盖点
- `TerminationSignal` / `TerminationIdPool` 的构造语义。
- `NodeStatus`、`CTreeEvent` 的枚举值。

## 关键场景
- `TerminationSignal` 默认 `id == -1`、`source == "input"`；构造参数名为 `_id` 与 `source`，支持只传 `source` 等部分关键字构造。
- `TerminationIdPool` 原样保存传入的 ID 列表（包括空列表与单元素列表）。
- `NodeStatus` 为 `IntEnum`，可与整数比较，成员数为 3（`NOT_STARTED=0`、`RUNNING=1`、`STOPPED=2`）。
- `CTreeEvent` 任务常量包含 `TASK_INPUT`、`TASK_SUCCESS`、`TASK_ERROR`、`TASK_RETRY`、`TASK_SKIP`，终止常量包含 `TERMINATION_INPUT`、`TERMINATION_MERGE`。

## 运行方式

```bash
uv run pytest tests/runtime/test_types.py -v
uv run pytest tests/runtime/test_types.py -k "termination_signal or id_pool" -v
uv run pytest tests/runtime/test_types.py -k "termination" -v
```

## 注意事项
- 测试代码位于 `tests/runtime/test_types.py`，对应实现位于 `src/celestialflow/runtime/util_types.py`。
- `CTreeEvent` 的断言使用完整事件名（`TASK_RETRY == "task.retry"`），不依赖前缀常量；`TASK_SKIP` 也在同一用例中断言。
- 本文件未覆盖同模块的 `NodeMetrics` 与 `MetricsView`（`NodeMetrics` 在 `tests/reporter/test_snapshot.py` 中构造使用）。
