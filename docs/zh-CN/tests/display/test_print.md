# tests/display/test_print.py

> 📅 最后更新日期: 2026/12/18

## 作用

验证 `PrintObserver` 在真实 `TaskExecutor` 串行执行周期内的控制台输出与计数行为：

- 节点启动 / 结束时分别输出 `[{name}] start ...` 与 `[{name}] finish ...`；
- 任务总数 `total` 按输入事件累加且不重复计数，成功 / 失败计数与串行执行结果一致；
- 通过 `redirect_stdout` 捕获标准输出，不依赖真实终端。

`PrintObserver` 现已归属 `celestialflow.display` 模块（从 `celestialflow` 包根仍可导入），本文件是 `PrintObserver` 迁移后独立的测试入口。

## 核心测试对象

| 对象 | 来源 | 说明 |
|------|------|------|
| `PrintObserver` | `celestialflow`（`celestialflow.display` 导出） | 标准输出观察者，构造参数为输出前缀 `name`；`on_event` 按事件类型更新计数并 `print` 进度 |
| `PrintObserver.total` / `succeeded` / `failed` | 同上 | 普通整数计数属性（非 `ValueWrapper`），内部由实例 `Lock` 保护 `_skipped` 与上述计数的读写 |
| `TaskExecutor` | `celestialflow` | 任务执行宿主；测试使用 `execution_mode="serial"` 与默认观察者装配运行 |
| `ValueError` | 内建异常 | 测试函数 `raise_on_negative` 对负数抛出的异常，用于触发任务失败事件 |

## 关键辅助对象与函数

| 名称 | 用途 |
|------|------|
| `raise_on_negative(x)` | 测试用任务函数：`x < 0` 时抛 `ValueError(f"negative value: {x}")`，否则返回 `x * 10` |
| `io.StringIO` + `redirect_stdout(buffer)` | 捕获 `PrintObserver` 写入标准输出的文本，供子串断言 |

## 测试覆盖矩阵

| 分组 | 用例 | 覆盖目标 |
|------|------|---------|
| `TestPrintObserver` | `test_print_observer` | 串行执行 `[1, -1, 2]`：输出包含 `[PrintObserverTest] start` 与 `[PrintObserverTest] finish`，且 `total == 3`、`succeeded == 2`、`failed == 1` |

## 关键行为细节

### 执行与计数

测试创建一个 `PrintObserver("PrintObserverTest")` 与同名的 `TaskExecutor("PrintObserverTest", raise_on_negative, execution_mode="serial")`，通过 `executor.add_observer(observer)` 挂载后串行执行 `[1, -1, 2]`：

```python
observer = PrintObserver("PrintObserverTest")
executor = TaskExecutor("PrintObserverTest", raise_on_negative, execution_mode="serial")
executor.add_observer(observer)

buffer = io.StringIO()
with redirect_stdout(buffer):
    executor.run([1, -1, 2])

output = buffer.getvalue()
assert "[PrintObserverTest] start" in output
assert "[PrintObserverTest] finish" in output
assert observer.total == 3
assert observer.succeeded == 2
assert observer.failed == 1
```

- 3 个输入对应 3 次 `total` 累加；结束事件不会再次把任务计入 `total`，因此 `total` 保持为 3（不重复累加）。
- `1` 与 `2` 成功、`-1` 抛出 `ValueError` 失败，所以 `succeeded == 2`、`failed == 1`。
- 测试只断言输出中的 `start` / `finish` 前缀子串，不校验各任务逐条打印的完整文本格式。

### `PrintObserver` 输出事件

`PrintObserver.on_event` 当前仅关注以下事件（其余事件忽略）：

| 事件 | 输出格式（`name` 为构造参数） | 计数变化 |
|------|------------------------------|----------|
| `NodeStartEvent` | `[{name}] start total={total}` | — |
| `NodeEndEvent` | `[{name}] finish total={total}, skipped={_skipped}, succeeded={succeeded}, failed={failed}` | — |
| `TaskInputEvent` | `[{name}] total={total}(+1)` | `total += 1` |
| `TaskSkipEvent` | `[{name}] skipped={_skipped}(+1), total={total}` | `_skipped += 1` |
| `TaskSuccessEvent` | `[{name}] succeeded={succeeded}(+1), total={total}` | `succeeded += 1` |
| `TaskFailEvent` | `[{name}] failed={failed}(+1), total={total}` | `failed += 1` |

各分支在打印与更新计数前获取实例内部 `self._lock`，使 `thread` / `async` 执行模式下的计数读写串行化。

## 运行方式

```bash
# 全部执行
uv run pytest tests/display/test_print.py -v

# 仅 PrintObserver 用例
uv run pytest tests/display/test_print.py -k "print_observer" -v
```

## 注意事项

- 此用例同步执行 `TaskExecutor.run`，不启动后台线程，耗时在毫秒级。
- `PrintObserver` 已从 `celestialflow.observer` 迁出：旧路径 `celestialflow.observer.PrintObserver` 不再导出；当前包根 `celestialflow` 与 `celestialflow.display` 导出该类。
- 计数器现为普通 `int` 属性，断言直接比较 `observer.total` 等值，不再使用旧的 `.get()` 调用。
- 相关实现见 `src/celestialflow/display/core_print.py`。
