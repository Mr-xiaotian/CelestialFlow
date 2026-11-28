# src/celestialflow/benchmark/util_benchmark.py

> 📅 最終更新日: 2026/11/26

`benchmark/util_benchmark.py` は実行器とタスクグラフのパフォーマンスベンチマークテストを提供し、異なる実行モード / グラフモードの所要時間の差異を比較するために使用します。

> ⚠️ 本ファイルは benchmark の内部実装です；`benchmark_executor` と `benchmark_graph` は `celestialflow/__init__.py` で集中エクスポートされた後に、サポートされる公共 API となります。

## 設計目的

- `serial` / `thread` / `async` 実行モードの所要時間を比較する；
- `serial` / `thread` / `async` グラフモードと各実行モードの組み合わせを比較する；
- 並列化の効果を検証し、パフォーマンスボトルネックを発見する。

## 主要関数

### benchmark_executor

```python
type AnyTaskExecutor = TaskExecutor[Any, Any]

async def benchmark_executor(
    sync_executor: AnyTaskExecutor,
    async_executor: AnyTaskExecutor,
    task_source: Iterable[Any],
    execution_modes: list[str] | None = None,
) -> dict[str, Any]:
    """
    実行器のベンチマークテストを行います。

    :param sync_executor: 同期実行器テンプレート（serial/thread execution_mode で使用）
    :param async_executor: 非同期実行器テンプレート（async execution_mode で使用）
    :param task_source: タスクソース。タスクリストを生成するために使用
    :param execution_modes: 実行モードのリスト、デフォルト ["serial", "thread", "async"]
    :return: テスト結果辞書（use_time, execution_modes, table を含む）
    """
```

テストフロー:

1. `task_source` をまず全体として `task_list` に実体化する（`list(task_source)`）。これにより以降のすべてのモードが同じタスク群を実行する；
2. `execution_modes` を 1 つずつイテレートする；
3. `async` モードでは `async_executor` を、それ以外のモードでは `sync_executor` をクローンする:
   - [`util_clone.clone_node()`](./util_clone.md) を通じて全新のノードを作成し、前回実行の状態汚染を回避する；
4. `set_execution_mode(mode)` を呼び出して現在のテストモードを設定する；
5. `time.perf_counter()` で起点 `start_perf` を取得する:
   - `serial` / `thread`：`cloned_executor.run(task_list)`；
   - `async`：`await cloned_executor.run_async(task_list)`；
6. `time.perf_counter() - start_perf` をそのモードの所要時間として記録する；
7. `format_table(use_time, execution_modes, ["Time"])` で時間テーブルを出力して `print` し、結果辞書を返す。

> 計測区間は `run()` / `run_async()` の呼び出し全体を包むため、**実行期のリソース（lifecycle / log spout、オブザーバー）の組み立てと後片付けを含み**、純粋なタスク実行時間ではない。

出力例（`format_table` が生成する枠付きテーブル、数値の単位は秒；行名列は `#`、データ列は `Time`）:

```text
+--------+--------+
| #      | Time   |
+--------+--------+
| serial | 2.3401 |
| thread | 0.8932 |
| async  | 0.6714 |
+--------+--------+
```

### benchmark_graph

```python
async def benchmark_graph(
    sync_graph: TaskGraph,
    async_graph: TaskGraph,
    init_tasks_dict: Mapping[str, Iterable[Any]],
    graph_modes: list[str] | None = None,
    execution_modes: list[str] | None = None,
) -> dict[str, Any]:
    """
    タスクグラフのベンチマークテストを行います。``graph_mode × execution_mode`` の全ての組み合わせをカバーします。

    - ``sync_graph`` は ``execution_mode in {"serial", "thread"}`` のセルに使用；
    - ``async_graph`` は ``execution_mode == "async"`` のセルに使用；
    - ``graph_mode`` は現在のセルを ``run()`` で起動するか ``run_async()`` で起動するかを決定します。

    :param sync_graph: 同期タスクグラフテンプレート（serial/thread execution_mode で使用）
    :param async_graph: 非同期タスクグラフテンプレート（async execution_mode で使用）
    :param init_tasks_dict: 初期タスク辞書、キーはタスクラベル、値はタスクリスト
    :param graph_modes: グラフ実行モードのリスト、デフォルト ["serial", "thread", "async"]
    :param execution_modes: 実行モードのリスト、デフォルト ["serial", "thread", "async"]
    :return: テスト結果辞書（use_time, table, graph_modes, execution_modes を含む）
    """
```

テストフロー:

1. `init_tasks_dict` をまず全体として `base_tasks` に浅くコピーする（各ノードのタスクはさらに `list` に実体化する）。これによりすべてのセルが元のタスク集合から出発することを保証する；
2. `graph_modes` × `execution_modes` のすべての組み合わせをイテレートする；
3. タスクグラフをクローンする：`execution_mode == "async"` の場合は `async_graph` を、それ以外は `sync_graph` をクローンする；
   - `clone_graph()` は `TaskExecutor` / `TaskSplitter` / `TaskRouter` が混在するグラフをサポートする；それ以外のノード型を含む場合は `ConfigurationError` を送出する；
4. `set_graph_mode(graph_mode)` と `set_node_execution_mode(execution_mode)` を呼び出し、現在のセル用にタスク辞書をもう一度コピーする；
5. `time.perf_counter()` で起点 `start_perf` を取得する:
   - `graph_mode == "async"`：`await cloned_graph.run_async(run_tasks)`；
   - それ以外は `cloned_graph.run(run_tasks)` を実行する；このうち `execution_mode == "async"` の組み合わせは `asyncio.to_thread()` を通じて起動し、`benchmark_graph()` 自身のイベントループとの競合を回避する；
6. `time.perf_counter() - start_perf` を記録し、`format_table(test_table_list, graph_modes, execution_modes, "graph/execution")` で時間テーブルを出力する。行名列は `graph/execution`。

> 計測区間は同様に `run()` / `run_async()` の呼び出し全体を包み、実行期リソースの組み立てと後片付けを含む。

出力例（単位は秒）:

```text
+-----------------+--------+--------+--------+
| graph/execution | serial | thread | async  |
+-----------------+--------+--------+--------+
| serial          | 5.2341 | 3.4512 | 3.2123 |
| thread          | 2.1234 | 1.8912 | 1.6543 |
| async           | 2.0534 | 1.7345 | 1.4234 |
+-----------------+--------+--------+--------+
```

## 使用例

### 実行器のテスト

```python
import asyncio

from celestialflow import TaskExecutor
from celestialflow.benchmark.util_benchmark import benchmark_executor


def sync_task(x):
    return x * 2


async def async_task(x):
    await asyncio.sleep(0.01)
    return x * 2


sync_executor = TaskExecutor("SyncBench", sync_task)
async_executor = TaskExecutor("AsyncBench", async_task)

asyncio.run(
    benchmark_executor(
        sync_executor=sync_executor,
        async_executor=async_executor,
        task_source=range(1000),
        execution_modes=["serial", "thread", "async"],
    )
)
```

### タスクグラフのテスト

```python
import asyncio

from celestialflow import TaskExecutor, TaskGraph
from celestialflow.benchmark.util_benchmark import benchmark_graph


def process_a(x: int) -> int:
    return x * 2


def process_b(x: int) -> int:
    return x + 1


async def async_process_a(x: int) -> int:
    return x * 2


async def async_process_b(x: int) -> int:
    return x + 1


stage_a = TaskExecutor("A", process_a)
stage_b = TaskExecutor("B", process_b)
async_stage_a = TaskExecutor("A", async_process_a)
async_stage_b = TaskExecutor("B", async_process_b)

sync_graph = TaskGraph(name="SyncGraph")
sync_graph.set_nodes([stage_a, stage_b])
sync_graph.connect([stage_a], [stage_b])

async_graph = TaskGraph(name="AsyncGraph")
async_graph.set_nodes([async_stage_a, async_stage_b])
async_graph.connect([async_stage_a], [async_stage_b])

asyncio.run(
    benchmark_graph(
        sync_graph=sync_graph,
        async_graph=async_graph,
        init_tasks_dict={stage_a.get_name(): range(100)},
    )
)
```

## テストマトリックス

### 実行器テストの次元

| 次元 | 説明 |
|------|------|
| `serial` | シングルスレッド逐次実行 |
| `thread` | スレッドプール並行実行 |
| `async` | コルーチン非同期実行 |

### タスクグラフテストの次元

**Graph Mode（グラフモード）**:

- `serial`：ノードをメインスレッドで実行；
- `thread`：ノードを独立スレッドで実行；
- `async`：グラフがイベントループで統一的にスケジューリング；同期ノードはスレッドへ移して実行し、非同期ノードはコルーチンで直接実行する。

**Execution Mode（実行モード）**:

- `serial`：ノード内部で逐次実行；
- `thread`：ノード内部でスレッドプール実行；
- `async`：ノード内部でコルーチン非同期実行。

組み合わせ例:

| Graph \ Execution | serial | thread | async |
|-------------------|--------|--------|-------|
| serial | S-S | S-T | S-A |
| thread | T-S | T-T | T-A |
| async  | A-S | A-T | A-A |

## 戻り値

`benchmark_executor` は以下を返します:

- `use_time`：`list[list[float]]`。各 `execution_mode` が 1 行で、各行には要素が 1 つだけ入る（テーブルの唯一の `Time` 列に対応）。行の順序は `execution_modes` と一致
- `execution_modes`：テストされた実行モードのリスト（テーブルの行名に対応）
- `table`：フォーマット済み時間テーブル文字列（列名は `["Time"]`、行番号列の見出しはデフォルトの `#`）

`benchmark_graph` は以下を返します:

- `use_time`：`list[list[float]]`。`graph_modes × execution_modes` の所要時間マトリックス（行・列はテーブルと対応）
- `table`：フォーマット済み時間テーブル文字列（行名列は `graph/execution`）
- `graph_modes`：テストされたグラフモードのリスト（テーブルの行に対応）
- `execution_modes`：テストされた実行モードのリスト（テーブルの列に対応）

## 注意事項

1. **クローン機構**: 各テストで `clone_node()` / `clone_graph()` を通じてテンプレートをクローンし、状態汚染を回避します
2. **タスク固定**: `benchmark_executor` はまずタスクソースを実体化し、`benchmark_graph` は各セルごとにタスクリストを再コピーして、各モードが同じタスク群を実行することを保証
3. **リソース競合**: スレッドモードはリソース競合により結果が変動する可能性があります。複数回のテストを推奨
4. **非同期要件**: 2 つの関数はいずれも非同期関数であり、`await` または `asyncio.run()` が必要
5. **テンプレートの分離**: 同期 / 非同期テンプレートをそれぞれ別に提供する必要があります。`execution_mode="async"` には async 関数が必要なため
6. **マトリックスの完全性**: `benchmark_graph` はデフォルトで `serial/thread/async × serial/thread/async` の 9 通りの組み合わせをカバーします
7. **ノード型制限**: `clone_graph` は `TaskExecutor` / `TaskSplitter` / `TaskRouter` およびそれらの混合グラフをサポートします；それ以外のノード型を含む場合は `ConfigurationError` を送出します
8. **不正なモード**: `execution_modes` / `graph_modes` に `serial` / `thread` / `async` 以外の文字列を渡すと、`set_execution_mode()` / `set_graph_mode()` の箇所で `InvalidOptionError` を送出します
9. **計測の口径**: 両関数とも `time.perf_counter()` を使用し、計測区間は `run()` / `run_async()` の実行期リソースの組み立てと後片付けを含むため、数値は大きめになり純粋なタスク実行時間とは一致しません
10. **クローンで保持される設定**: `clone_node` は `name` / `func` / `execution_mode` / `max_workers` / `max_retries` / `max_queue_size` / `max_info` / `skip_func` と `retry_exceptions` をコピーします；登録済みのオブザーバーと実行期状態はコピーされません
11. **内部ツール**: `util_benchmark.py` 本体はベンチマークの内部モジュールです。外部コードは `from celestialflow import benchmark_executor, benchmark_graph` を通じてアクセスしてください
