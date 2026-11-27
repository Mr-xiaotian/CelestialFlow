# demo/demo_utils.py

> 📅 最后更新日期: 2026/11/26

## 作用

为 `demo/` 目录下的演示脚本提供共享的任务函数与辅助工具。本文件不是包的一部分，也不包含任何类；各 demo 通过 `from demo_utils import ...` 直接复用这些函数。

## 函数与演示文件的对应关系

```mermaid
flowchart TD
    subgraph Utils["demo_utils.py 函数"]
        direction TB
        Fib["fibonacci / fibonacci_async"]
        Sleep["sleep_1 / add_one_sleep"]
        Compute["square / add_offset / add_5 / add_10 / add_15"]
        Url["generate_urls / log_urls / download / parse<br/>及 *_sleep 变体"]
        Download["download_to_file"]
        ETL["extract_record / transform_normalize<br/>transform_enrich / load_record"]
        Async["async_double / async_to_str"]
        Router["router_even"]
        Misc["no_op / sum_int"]
    end

    Fib --> Executor["demo_executor.py"]
    Fib --> Observer["demo_observer.py"]
    Fib --> Redis["demo_redis.py"]
    Sleep --> Structure["demo_structure.py"]
    Sleep --> Nodes["demo_nodes.py"]
    Sleep --> Web["demo_web.py"]
    Sleep --> Redis
    Compute --> Structure
    Url --> Nodes
    Download --> Redis
    ETL --> Graph["demo_graph.py"]
    Async --> Graph
    Router --> Nodes
    Misc --> Nodes
    Misc --> SkipDedup["demo_skip_dedup.py"]
    Misc --> Redis
```

> 图中只展示主要依赖关系；`add_offset` 仅被 `add_5` / `add_10` / `add_15` 间接使用，纯逻辑版 `generate_urls` / `log_urls` / `download` / `parse` 由对应的 `*_sleep` 变体调用。

## 通用计算函数

| 函数 | 行为 |
|------|------|
| `fibonacci(n)` | 同步迭代版斐波那契，时间复杂度 O(n)；`n <= 0` 抛 `ValueError`，`n == 1 or n == 2` 返回 `1` |
| `fibonacci_async(n)` | 异步迭代版，算法同上；每 8 轮 `await asyncio.sleep(0)` 出让事件循环 |
| `no_op(n)` | 原样返回输入，常用于 `TaskSplitter` 或需要透传任务的节点 |
| `sum_int(num)` | 对可迭代的整数求和 |
| `square(x)` | `sleep(1)` 后返回 `x * x`，用于模拟耗时任务 |
| `add_offset(x, offset=10)` | 先检查 `x > 30` 并抛 `ValueError`，再 `sleep(1)`，返回 `x + offset` |
| `add_5` / `add_10` / `add_15` | 分别以 `offset=5` / `10` / `15` 调用 `add_offset` |

## sleep 变体

- `sleep_1(n)`：`sleep(1)` 后原样返回 `n`，用于让有环图持续流转。
- `add_one_sleep(n)`：`sleep(1)` 后返回 `n + 1`；`n > 30` 与 `n == 0` 会抛 `ValueError`。源码末尾虽然还写了 `n is None` 分支，但 `None` 会先在 `n > 30` 的比较处抛 `TypeError`，因此该分支实际不可达。

## URL 处理函数（demo_nodes 用）

纯逻辑版本：

- `generate_urls(x)`：返回 1~4 个形如 `url_{x}_{i}` 的元组。
- `log_urls(data)`：当 `data == ("url_1_0", "url_1_1")` 时抛 `ValueError`，否则返回 `Logged({data})`。
- `download(url)`：URL 中包含 `url_3` 时抛 `ValueError`，否则返回 `Downloaded({url})`。
- `parse(url)`：提取 URL 中的所有数字并拼接为整数；结果为偶数或 3 的倍数时抛 `ValueError`（0 属于偶数，因此也会抛错）。

`*_sleep` 变体先 `sleep(random.randint(4, 6))`，再调用对应的纯逻辑版本：

- `generate_urls_sleep`
- `log_urls_sleep`
- `download_sleep`
- `parse_sleep`

`download_to_file(task: tuple[str, str])` 接收 `(url, file_path)`：

1. 用 `requests.get(url, timeout=10)` 下载并 `raise_for_status()`；
2. 自动创建目标文件的父目录；
3. 以二进制写入文件；
4. 返回 `"Downloaded {url} → {file_path}"`。

任何异常都会被包装为 `RuntimeError("Download failed: ...")`。

## ETL 模拟函数（demo_graph 用）

| 函数 | 行为 |
|------|------|
| `extract_record(raw_id)` | `sleep(0.5)` 后生成 `{"id": raw_id, "value": raw_id * 10, "label": "item_{raw_id}"}` |
| `transform_normalize(record)` | `sleep(0.3)` 后追加 `normalized = value / 100.0` |
| `transform_enrich(record)` | `sleep(0.3)` 后追加 `category = "even" / "odd"` |
| `load_record(record)` | `sleep(0.2)` 后返回 `"Saved record #{id} (category=...)"` |

## 异步辅助函数（demo_graph 用）

- `async_double(n)`：`await asyncio.sleep(0.3)` 后返回 `n * 2`。
- `async_to_str(n)`：`await asyncio.sleep(0.2)` 后返回 `f"result={n}"`。

## 路由辅助函数

- `router_even(n)`：`TaskRouter` 演示用的路由函数。偶数返回 `{"StageA": n}`，奇数返回 `{"StageB": n}`。

## 运行方式

本文件是共享模块，不直接运行。由于它不在任何包内，需要在 `demo/` 目录下导入：

```bash
cd demo
python -c "from demo_utils import fibonacci, router_even; print(fibonacci(10)); print(router_even(4))"
```

输出：

```text
55
{'StageA': 4}
```

## 注意事项

1. **仅供 demo 使用**：`tests/` 中没有对应副本，也没有测试引用本模块；不要在单元测试中依赖这些演示函数。
2. **`requests` 网络依赖**：`download_to_file` 需要外网访问能力，隔离网络环境下不可用。
3. **下载路径由调用方决定**：`download_to_file` 的路径来自入参，父目录不存在时会自动创建；`demo_redis.py` 传入的是相对路径 `temp/download/...`。
4. **随机 sleep**：URL 的 `*_sleep` 变体每次随机等待 4~6 秒，完整运行 `demo_nodes.py` 可能持续数十秒。

## 依赖

- `requests`
