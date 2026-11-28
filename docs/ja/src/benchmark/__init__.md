# src/celestialflow/benchmark/__init__.py

> 📅 最終更新日: 2026/11/26

CelestialFlow のベンチマークテストとクローンツールのモジュールであり、実行器 / タスクグラフのクローン（clone）とベンチマークテスト（benchmark）機能を提供します。

本モジュールは依存チェーンの最上位に位置し、他のモジュールに依存できますが、他のモジュールから依存されるべきではありません。

## サブモジュール

| ファイル | 説明 |
|------|------|
| `util_benchmark.py` | 実行器とタスクグラフのパフォーマンスベンチマークテスト |
| `util_clone.py` | 内蔵ノードとタスクグラフのクローンツール |

## エクスポートされるシンボル

`benchmark/__init__.py` はモジュールの docstring のみを含みます: `__all__` も import 文も定義されていないため、サブパッケージ自体はシンボルをエクスポートしません（`from celestialflow.benchmark import ...` は `ImportError` を送出します）。関連関数は以下の 2 つの方法で公開されます:

- `benchmark_executor` と `benchmark_graph` はトップレベルパッケージのエントリ `celestialflow/__init__.py` で集中エクスポートされ、`from celestialflow import ...` で直接インポートできます
- `clone_node` / `clone_graph` は **benchmark 内部ツール** に属し、公共 API ではありません。`celestialflow.benchmark.util_clone` から直接インポートしてください。

| シンボル | 定義場所 | 推奨インポート方法 | 説明 |
|------|---------|-------------|------|
| `benchmark_executor` | `util_benchmark.py` | `from celestialflow import benchmark_executor` | 同期/非同期 `TaskExecutor` のマルチモードベンチマークテスト |
| `benchmark_graph` | `util_benchmark.py` | `from celestialflow import benchmark_graph` | `TaskGraph` 全体のマルチモードベンチマークテスト |
| `clone_node` | `util_clone.py` | `from celestialflow.benchmark.util_clone import clone_node` | 内蔵タスクノードをクローンし、`TaskExecutor` / `TaskSplitter` / `TaskRouter` の型を保持（内部ツール） |
| `clone_graph` | `util_clone.py` | `from celestialflow.benchmark.util_clone import clone_graph` | 完全な `TaskGraph`（全ノードと接続関係を含む）をクローン（内部ツール） |

> 注: `clone_node` / `clone_graph` はトップレベルパッケージエントリの `__all__` に含まれず、benchmark 内部ツールに属します。ベンチマークテストの記述や、ノード / グラフ設定を迅速に再利用する必要があるシナリオでのみ使用することを推奨します。

## 使用例

```python
from celestialflow import TaskExecutor, TaskGraph, TaskRouter, TaskSplitter
from celestialflow.benchmark.util_clone import clone_graph


def split(task: int) -> list[int]:
    return [task, task + 1]


def route(task: int) -> dict[str, int]:
    return {"even": task} if task % 2 == 0 else {"odd": task}


def work(task: int) -> int:
    return task * 2


splitter = TaskSplitter("split", split)
router = TaskRouter("route", route)
even = TaskExecutor("even", work)
odd = TaskExecutor("odd", work)

graph = TaskGraph(name="Demo", graph_mode="thread")
graph.set_nodes([splitter, router, even, odd])
graph.connect([splitter], [router])
graph.connect([router], [even, odd])

cloned = clone_graph(graph)

print(cloned.get_nodes())                        # ['split', 'route', 'even', 'odd']
print(cloned.get_edges())                        # 元のグラフと一致
print(type(cloned.node_dict["split"]).__name__)  # TaskSplitter
print(type(cloned.node_dict["route"]).__name__)  # TaskRouter
```

> `clone_graph` はグラフ内の**登録済み全ノード**（`get_nodes()` の順序）を対象とし、非連結成分やソースノードのない循環グラフも完全にコピーできます；ノード型は `TaskExecutor` / `TaskSplitter` / `TaskRouter` に限られ、それ以外の型は `ConfigurationError` を送出します。

## モジュール依存関係

```mermaid
graph TD
    subgraph benchmark
        UB["util_benchmark"]
        UC["util_clone"]
    end

    subgraph node
        N["TaskExecutor / TaskSplitter / TaskRouter"]
    end

    subgraph graph
        G["TaskGraph"]
    end

    subgraph runtime
        R["format_table / clone_event_client / ConfigurationError"]
    end

    UB --> UC
    UB --> N
    UB --> G
    UB --> R
    UC --> N
    UC --> G
    UC --> R
```

## 注意事項

- **クローン機構**: すべてのクローン操作は新しいインスタンスを構築し主要なパラメータをコピーすることで実現され、元オブジェクトとクローンオブジェクトは完全に独立しています
- **状態の隔離**: ベンチマークテストでは各実行でクローンオブジェクトを使用し、状態汚染がテスト結果に影響するのを防ぎます
- **クローン保真度**: `clone_node` は `name` / `func` / `execution_mode` / `max_workers` / `max_retries` / `max_queue_size` / `max_info` / `skip_func` と `retry_exceptions` をコピーします；登録済みのオブザーバー、実行期キュー、グラフレベルの ticker、統計結果はクローンに引き継がれません
- **関数参照**: クローンは関数 / 呼び出し可能オブジェクトの参照のみをコピーし、関数自体をディープコピーしません
- **イベントクライアント**: `clone_graph` は `clone_event_client()` でイベントクライアントを処理します；`LocalEventClient` は新しい独立インスタンスを取得し、その他の実装は当面同一インスタンスを共有します
- **非同期要件**: `benchmark_executor` と `benchmark_graph` はどちらも非同期関数であり、`await` または `asyncio.run()` での呼び出しが必要です
- **内部ツールの位置付け**: `clone_node` / `clone_graph` は公共 API ではなく、benchmark 内部実装の調整に伴いシグネチャやセマンティクスが変更される可能性があります
- **ノード型制限**: クローンは `TaskExecutor` / `TaskSplitter` / `TaskRouter` およびそれらの混合グラフをサポートします；それ以外のノード型を含む場合は `ConfigurationError` を送出します
