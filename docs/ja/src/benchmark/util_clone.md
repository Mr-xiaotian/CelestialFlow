# src/celestialflow/benchmark/util_clone.py

> 📅 最終更新日: 2026/11/26

`benchmark/util_clone.py` は**ノードとタスクグラフのクローン**ツールを提供し、ベンチマークテストと設定の再利用に使用します。フレームワーク内蔵のタスクノード `TaskExecutor` / `TaskSplitter` / `TaskRouter` のみをサポートし、クローン時にノードのサブクラス型を保持します。

> ⚠️ 本ファイルは benchmark の内部ツールに属し、**公共 API ではありません**；`clone_node` / `clone_graph` は `celestialflow` トップレベルパッケージのエントリからエクスポートされません。必要な場合は `celestialflow.benchmark.util_clone` から直接インポートしてください。

## 設計目的

パフォーマンステストでは同じグラフ設定を繰り返し実行する必要がありますが、`TaskGraph` / ノードインスタンスは単一回使用のオブジェクトであり、実行によって内部状態が変更されます。クローンツールは全新のインスタンスを構築して独立したコピーを作成し、状態汚染を回避します。

## 核心関数

### clone_node

```python
type CloneableTaskNode = (
    TaskExecutor[Any, Any] | TaskSplitter[Any, Any] | TaskRouter[Any, Any]
)

@overload
def clone_node[T, R](node: TaskExecutor[T, R]) -> TaskExecutor[T, R]: ...

@overload
def clone_node[T, RItem](node: TaskSplitter[T, RItem]) -> TaskSplitter[T, RItem]: ...

@overload
def clone_node[T, Y](node: TaskRouter[T, Y]) -> TaskRouter[T, Y]: ...

def clone_node(node: CloneableTaskNode) -> CloneableTaskNode: ...
```

クローンフロー:

1. `_get_clone_init_kwargs(node)` で構築パラメータを収集する；
2. `isinstance` に基づいて具体的な型（`TaskExecutor` / `TaskSplitter`、それ以外は `TaskRouter`）を選択して新しいインスタンスを構築する；
3. `set_retry_exceptions(*node.retry_exceptions)` でリトライ例外設定をコピーする；
4. 独立した新しいノードを返す。元ノードのオブザーバー、キュー、イベントクライアントは再利用しない。

コピーされる設定:

| 設定 | 説明 |
|------|------|
| `name` | ノード名 |
| `func` | タスク関数（参照のみをコピーし、ディープコピーしない） |
| `execution_mode` | 実行モード |
| `max_workers` | 並行数の上限 |
| `max_retries` | 最大リトライ回数 |
| `max_queue_size` | キューの容量上限 |
| `max_info` | ログ情報の最大長 |
| `skip_func` | タスクスキップ判定関数（参照をコピー） |
| `retry_exceptions` | リトライ可能な例外型（構築後に `set_retry_exceptions()` でコピー） |

**コピーされない内容**:

- 登録済みのオブザーバー（`add_observer()` / `observers`）；
- イベントクライアント（`TaskGraph.set_nodes()` / `set_ctree()` によって再注入される）；
- 実行期のキュー、カウンタ、統計結果。

> 型シグネチャは 3 種類の内蔵ノードのみを受け付けます；実行時は `isinstance` 分岐で構築され、追加の明示的な型検証は行いません。カスタムノードのサブクラスを渡さないでください。

### clone_graph

```python
def clone_graph(graph: TaskGraph) -> TaskGraph: ...
```

クローンフロー:

1. `graph.get_nodes()` で**登録済みの全ノード**を取得する（登録順、非連結成分やソースノードのない循環グラフを含む）；
2. `graph.node_dict` からノードを 1 つずつ取り出して型を検査する：`TaskExecutor` / `TaskSplitter` / `TaskRouter` のいずれかでなければ `ConfigurationError` を送出する；
3. 各ノードに対して `clone_node()` を呼び出し、「元ノード名 → クローンノード」のマッピングを構築する；
4. `graph.name`、`graph.graph_mode` で新しい `TaskGraph` を作成し、`set_nodes()` でクローンノードをすべて登録する；
5. `graph.order_graph.out_edges` を走査して接続を再構築し（空の出辺はスキップ）、元のグラフの辺関係を保持する；
6. `clone_event_client(graph.ctree_client)` でクローングラフのイベントクライアントを設定する。

> `clone_graph` は**登録済みの全ノード**をカバーします：非連結ノードやソースノードのない循環グラフも完全にコピーできます。クローングラフのノード順序は `graph.get_nodes()` と一致します。

> `clone_event_client()` は `LocalEventClient` に対して新しいローカルインスタンスを返します；その他のイベントクライアント実装は当面同一インスタンスをそのまま再利用します（共有）。

## 使用例

### 単一ノードのクローン

```python
from celestialflow import TaskExecutor, TaskSplitter
from celestialflow.benchmark.util_clone import clone_node


def process(x: int) -> int:
    return x * 2


executor = TaskExecutor(
    "Processor",
    process,
    execution_mode="thread",
    max_workers=10,
    max_retries=3,
)
cloned = clone_node(executor)
print(type(cloned).__name__, cloned.execution_mode)  # TaskExecutor thread
executor.run(range(10))   # 元オブジェクトとクローンオブジェクトの状態は独立
cloned.run(range(10))

splitter = TaskSplitter("Splitter", lambda x: [x, x + 1])
cloned_splitter = clone_node(splitter)
print(type(cloned_splitter).__name__)  # TaskSplitter
```

### タスクグラフのクローン（内蔵ノードの混合型を含む）

```python
from celestialflow import TaskExecutor, TaskGraph, TaskRouter, TaskSplitter
from celestialflow.benchmark.util_clone import clone_graph

splitter = TaskSplitter("split", lambda task: [task, task + 1])
router = TaskRouter(
    "route",
    lambda task: {"even": task} if task % 2 == 0 else {"odd": task},
)
even = TaskExecutor("even", lambda task: task)
odd = TaskExecutor("odd", lambda task: task)

graph = TaskGraph(name="CloneDemo", graph_mode="thread")
graph.set_nodes([splitter, router, even, odd])
graph.connect([splitter], [router])
graph.connect([router], [even, odd])

cloned = clone_graph(graph)

print(cloned.get_nodes())  # ['split', 'route', 'even', 'odd']
print(cloned.get_edges())
# {'split': ['route'], 'route': ['even', 'odd'], 'even': [], 'odd': []}
print(type(cloned.node_dict["split"]).__name__)   # TaskSplitter
print(type(cloned.node_dict["route"]).__name__)   # TaskRouter
```

### 非連結グラフとソースノードのない循環グラフ

```python
from celestialflow import TaskExecutor, TaskGraph
from celestialflow.benchmark.util_clone import clone_graph

a = TaskExecutor("A", lambda x: x)
b = TaskExecutor("B", lambda x: x)
c = TaskExecutor("C", lambda x: x)

graph = TaskGraph("Disconnected")
graph.set_nodes([a, b, c])
graph.connect([a], [b])  # C は非連結ノード

cloned = clone_graph(graph)
print(cloned.get_nodes())  # ['A', 'B', 'C']
print(cloned.get_edges())  # {'A': ['B'], 'B': [], 'C': []}
```

## 注意事項

1. **ノード型制限**：`TaskExecutor` / `TaskSplitter` / `TaskRouter` のみをサポートします；`clone_graph` は他のノード型に遭遇すると `ConfigurationError` を送出し、部分的なクローン結果も生成しません。
2. **サブクラス型の保持**：`TaskSplitter` / `TaskRouter` はクローン後もそれぞれの型のままで、`TaskExecutor` に退化しません。
3. **全ノードのカバー**：クローンは `graph.get_nodes()` に基づくため、非連結成分やソースノードのない循環グラフも完全にコピーできます。
4. **状態の独立**：クローン体は全新のインスタンスです；クローンノードの設定を変更しても元ノードには影響しません。
5. **設定の欠落はごくわずか**：`clone_node` は `max_queue_size` と `skip_func` をコピーします；オブザーバー、実行期キュー、実行統計はコピーしません。`clone_graph` も元のグラフのグラフレベル観測者と登録済み ticker を引き継がないため、必要に応じてクローン後に再登録してください。
6. **関数参照**：関数 / 呼び出し可能オブジェクトの参照のみをコピーし、ディープコピーしません。
7. **内部ツール**：シグネチャとセマンティクスは benchmark 内部実装の調整に伴い変更される可能性があるため、業務コードで依存することは推奨しません。
