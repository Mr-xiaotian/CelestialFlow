# tests/benchmark/test_clone.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.benchmark.util_clone` の `clone_node` と `clone_graph` を検証し、クローン後のノード / タスクグラフが属性、構造、イベントクライアントの面で元のオブジェクトと等価であり、かつ元のオブジェクトから独立していることを確認します。テストはフレームワーク組み込みの 3 種類のノード（`TaskExecutor` / `TaskSplitter` / `TaskRouter`）、および非連結ノード、ソースのない循環グラフ、組み込みノード型の混在などのグラフ構造をカバーします。

## コアテスト対象

- `clone_node`：単一の組み込みタスクノードをクローンし、同じ型の新しいインスタンスを返す。
  - `name`、`func`（同一の関数オブジェクト）、`execution_mode`、`max_workers`、`max_retries`、`max_queue_size`、`max_info`、`skip_func` を保持する。
  - `set_retry_exceptions(*node.retry_exceptions)` でリトライ例外のタプルをコピーする。
  - クローン体は元ノードの観測者、キュー、イベントクライアントを再利用しない。
- `clone_graph`：`TaskGraph` 全体をクローンする。
  - `graph.get_nodes()`（グラフに登録済みの全ノード）を走査して 1 つずつ `clone_node` を呼び出すため、非連結成分も完全にコピーされる。
  - グラフ名、`graph_mode`、すべてのエッジを保持する。
  - `clone_event_client(graph.ctree_client)` でイベントクライアントを生成する。デフォルトの `LocalEventClient` は新しいインスタンスを作成し（テストはクローン前後で 2 つのオブジェクトであることをアサート）、その他の `EventClient` 実装は現在そのまま同じインスタンスを再利用する。
  - `TaskExecutor` / `TaskSplitter` / `TaskRouter` のみをサポートし、その他のノード型に遭遇すると `ConfigurationError` を送出する。
- `LocalEventClient`：イベントクライアントを明示的に設定しない場合に `TaskGraph` が使用するデフォルトのローカルクライアント。クローングラフのイベントバスの独立性を検証するために使用する。

## 主要テストシナリオ

### `clone_node` と 3 種類の組み込みノード

- **`TaskExecutor`**：クローン後も `name` / `func` / `execution_mode` が一致する；クローン体は別オブジェクトである；クローン体の `execution_mode` を変更しても元オブジェクトに影響しない。
- **`TaskSplitter`**：クローン後も `TaskSplitter` のままで、コア属性と `retry_exceptions` を保持する。
- **`TaskRouter`**：クローン後も `TaskRouter` のままで、コア属性と `retry_exceptions` を保持する。

### `clone_node` をグラフノードとして使う

同じアサート群（属性一致、オブジェクト独立、変更が互いに影響しない）を再利用し、`clone_node` がグラフノードの文脈でもセマンティクスが変わらないことを確認します。

### `clone_graph` の構造と独立性

- 単純 DAG（`A → B → C`）：クローン後、ソースノード、`OrderGraph` のノード集合、出辺隣接リストがすべて一致する。
- クローングラフ内のノード `A` の `execution_mode` を変更しても、元グラフのノード `A` に影響しない。
- デフォルトの `LocalEventClient` はクローン後もインスタンスが独立している。

### `clone_graph` の境界構造

- **非連結ノード**：`A → B` かつ `C` が孤立している場合、クローングラフは依然として `A`、`B`、`C` を含み、`C` の出辺は空リストである。
- **ソースのない循環グラフ**：`graph_mode="thread"` の `A ↔ B` の循環にはソースノードが存在しないが、クローングラフは `graph_mode`、ノード集合、双方向のエッジを保持する。
- **組み込みノードの混在**：`TaskSplitter → TaskRouter → [TaskExecutor, TaskExecutor]` をクローンした後も、各ノードの型とエッジ関係が変わらない。

## テストカバレッジマトリクス

| テスト関数 | カバレッジ目標 |
|----------|----------|
| `test_clone_node_executor_same_attributes` | `TaskExecutor` のクローン後に主要属性が一致する |
| `test_clone_node_executor_different_object` | クローンが新しいオブジェクトを返す |
| `test_clone_node_executor_independent` | クローンの変更が元のエグゼキュータに影響しない |
| `test_clone_node_splitter_same_attributes` | `TaskSplitter` の型、属性、リトライ設定が一致する |
| `test_clone_node_router_same_attributes` | `TaskRouter` の型、属性、リトライ設定が一致する |
| `test_clone_graph_node_same_attributes` | グラフノードとして使う場合もクローンがコア属性を保持する |
| `test_clone_graph_node_different_object` | グラフノードとして使う場合に独立したオブジェクトを返す |
| `test_clone_graph_node_independent` | グラフノードとして使う場合、クローンの変更が元ノードに影響しない |
| `test_clone_graph_structure` | DAG 構造、ソースノード、`OrderGraph` のノードとエッジが一致する |
| `test_clone_graph_independent` | クローングラフのノード変更が元グラフに影響しない |
| `test_clone_graph_creates_independent_local_event_client` | ローカルイベントクライアントのインスタンスが独立している |
| `test_clone_graph_keeps_disconnected_nodes` | 非連結ノードも完全にクローンされる |
| `test_clone_graph_keeps_cycle_without_source_nodes` | thread モードのソースなし循環グラフもクローンできる |
| `test_clone_graph_keeps_builtin_node_types` | 組み込みノード型の混在とエッジ構造が変わらない |

```mermaid
flowchart LR
    G["TaskGraph<br/>登録済みの全ノード"] --> CN["clone_node<br/>TaskExecutor / TaskSplitter / TaskRouter"]
    CN --> CG["clone_graph<br/>set_nodes + connect"]
    CG --> EC["clone_event_client<br/>独立したイベントクライアント"]
    CG --> OUT["構造は一致<br/>オブジェクトは独立"]
```

## 実行方法

```bash
# すべて実行
pytest tests/benchmark/test_clone.py -v

# 単一ノードのクローンテストのみ
pytest tests/benchmark/test_clone.py -k "clone_node" -v

# グラフクローンテストのみ
pytest tests/benchmark/test_clone.py -k "clone_graph" -v

# スプリッタ / ルータのクローンテストのみ
pytest tests/benchmark/test_clone.py -k "splitter or router" -v
```

## パフォーマンス参考

| テストクラス | 所要時間 |
|--------|------|
| `TestUtilClone` | サブ秒（純粋なメモリ内オブジェクト構築で、I/O なし） |

## 重要な詳細

- クローングラフは `get_order_graph()` が返す `OrderGraph` でノード集合と出辺隣接リストを検証します。`get_source_nodes()` にアクセスすると、同時にクローングラフの `_build_analysis` もトリガーされます。
- `clone_graph` はソースノードの走査に依存せず、`graph.get_nodes()` を入口とするため、孤立ノードやソースなし循環グラフもコピーできます。
- クローングラフはすべてのエッジを再構築します：`graph.order_graph.out_edges` を走査し、空の隣接リストをスキップして、クローンノードで改めて `connect()` します。
- `LocalEventClient` の独立性検証により、クローングラフが独立したイベントバスを持ち、実行時状態が相互に干渉しないことを確認します。ノードのクローンも同様に観測者をコピーしないため、カウンターを持つ観測者が 2 つのグラフで二重にカウントされることはありません。

## 注意事項

- クローンツールは `benchmark_graph` / `benchmark_executor` 内部でグラフやノードをコピーし、異なる `graph_mode × execution_mode` 組み合わせの実行状態を分離するために使用されます。
- ソースファイルの末尾には歴史的に残されたコメント行が 1 行あり、既に存在しない `tests/utils/test_utils_clone.py` を指しています。上方の `pytest` コマンドを基準としてください。
- 関連実装は `src/celestialflow/benchmark/util_clone.py` にあります。
