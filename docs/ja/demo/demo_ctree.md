# demo/demo_ctree.py

> 📅 最終更新日: 2026/11/26

## 目標

`celestialtree` クライアントで CelestialFlow 既定の `LocalEventClient` を置き換える方法を示す。

既定では、`TaskGraph` と `TaskExecutor` は `LocalEventClient` を使用する：イベントはローカルで増分 ID を生成するだけで、現在のプロセスから出ることはない。`set_ctree(CelestialTreeClient(...))` を呼び出すと、タスクの入力、成功、失敗、リトライ、終了シグナルなどのイベントが CelestialTree サービスに送信され、そのクライアントインターフェースからタスクの血縁（provenance / ancestors / descendants）を照会できる。

## 既定と置き換え

### タスクグラフ

`TaskGraph.set_ctree()` はクライアントをグラフ内のすべてのノードに同期的に注入する：

```python
from celestialtree import Client as CelestialTreeClient

from celestialflow import TaskGraph

client = CelestialTreeClient(
    host="127.0.0.1",
    http_port=7777,
    grpc_port=7778,
    transport="http",
)

graph = TaskGraph("demo_ctree_graph", graph_mode="thread")
graph.set_ctree(client)  # 既定の LocalEventClient を置き換える
```

### 単一ノード

タスクグラフを経由しない場合でも、ノード自身が保持するイベントクライアントを置き換えられる：

```python
from celestialflow import TaskExecutor
from celestialtree import Client as CelestialTreeClient

client = CelestialTreeClient(host="127.0.0.1", http_port=7777, grpc_port=7778)
executor = TaskExecutor("StandaloneSquare", lambda x: x * x, execution_mode="thread")
executor.set_ctree(client)
```

## デモシナリオ

### `demo_graph_with_ctree`

2 ノードのタスクグラフ：

```mermaid
flowchart LR
    Adder["Adder<br/>thread | 2 workers"] --> Square["Square<br/>thread | 2 workers"]
```

- `Adder` → タプル形式のタスクを加算する
- `Square` → 入力の 2 乗を求める
- グラフモード：`graph_mode="thread"`
- 注入タスク：`[(1, 2), (3, 4), (5, 6)]`
- 実行前にイベントクライアントの型を表示し、実行後は捕捉した成功イベントで CelestialTree に照会する

### `demo_executor_with_ctree`

単一の `StandaloneSquare` エグゼキュータ。入力は `[2, 3, 4]` で、グラフを構築しない場合の接続方法を示す。

## イベント捕捉とトレーサビリティ

`EventCapture` は demo 内の軽量オブザーバーで、対象ノードの `TaskSuccessEvent` のみにマッチし、以下を記録する：

- `task_id`：成功タスクに対応する入力イベント ID
- `success_id`：成功イベント ID

実行終了後、demo は CelestialTree クライアントで順に以下を照会する：

| インターフェース | 説明 |
|------|------|
| `get_event(event_id)` | 単一イベントの型、親イベント、タイムスタンプを読み取る |
| `ancestors(event_id)` | 祖先イベント ID のリストを照会する |
| `provenance(event_id)` | `parents` でネストされた血縁構造を返す |
| `descendants(event_id)` | `children` でネストされた子孫構造を返す |

`provenance` と `descendants` はいずれもネストされた辞書であり、demo 内の `_collect_ids()` が `parents` / `children` フィールドに従って再帰的にイベント ID のリストへ展開するため、ターミナルで読みやすい。

## 設定

| 環境変数 | デフォルト値 | 説明 |
|------|------|------|
| `CTREE_HOST` | `127.0.0.1` | CelestialTree サービスのアドレス |
| `CTREE_HTTP_PORT` | `7777` | HTTP ポート。イベント照会は常に HTTP を使用する |
| `CTREE_GRPC_PORT` | `7778` | gRPC ポート |
| `CTREE_TRANSPORT` | `http` | イベント報告の転送方式。`http` または `grpc` を選択可能 |

スクリプト起動時に `load_dotenv()` を呼び出すため、リポジトリルートの `.env` に設定した内容が自動的に有効になる。未設定の場合は上表のデフォルト値を使用する。

## 発生しうる問題

1. **CelestialTree サービスを起動する必要がある**：`main()` はまず `health()` を呼び出し、接続に失敗するとメッセージを表示してそのまま戻り、デモを続行しない。
2. **gRPC はイベント報告にのみ影響する**：`CTREE_TRANSPORT="grpc"` の場合、イベントは gRPC で送信されるが、`get_event` / `ancestors` / `provenance` / `descendants` などの照会インターフェースは依然として HTTP を使用するため、HTTP ポートも利用可能である必要がある。
3. **イベント ID はサーバー側で生成される**：実行ラウンドごとに ID は変化し、出力例の数字は参考にすぎない。
4. **アサーションなし**：デモスクリプトであり、トレーサビリティ結果の正しさを検証せず、クライアントインターフェースの使い方のみを示す。
5. **追跡には追加のネットワークオーバーヘッドが発生する**：各タスクイベントは同期的に 1 回リクエストを送信するため、タスク量が多い場合は CelestialTree サービスのスループットを評価することを推奨する。

## 実行方法

```bash
# HTTP（デフォルト）
python demo/demo_ctree.py

# gRPC
# PowerShell
$env:CTREE_TRANSPORT="grpc"; python demo/demo_ctree.py
# Bash
CTREE_TRANSPORT=grpc python demo/demo_ctree.py
```

`__main__` は `demo_graph_with_ctree()` と `demo_executor_with_ctree()` を順に実行する。

## 期待される動作

ターミナルにはまず CelestialTree のバージョンと転送方式が表示され、その後 2 つの例それぞれのイベントクライアント置き換え結果とトレーサビリティ情報が出力される。例は以下のとおり：

```text
CelestialTree version: {'name': 'CelestialTree', 'version': '...'} transport=http

=== タスクグラフ：graph.set_ctree(client) ===
  既定イベントクライアント: celestialflow.runtime.util_event.LocalEventClient
  置き換え後のイベントクライアント: celestialtree.client.Client
  最後の成功イベント: 40037（合計 3 回成功）
  event       : type=task.success, parents=[40032]
  input event : task.input [40032]
  ancestors   : [40025]
  provenance  : 40037 <- 40032 <- 40030 <- 40025
  descendants : 40032 -> 40037

=== 単一ノード：executor.set_ctree(client) ===
  既定イベントクライアント: celestialflow.runtime.util_event.LocalEventClient
  置き換え後のイベントクライアント: celestialtree.client.Client
  最後の成功イベント: 40044（合計 3 回成功）
  event       : type=task.success, parents=[40040]
  input event : task.input [40040]
  ancestors   : [40040]
  provenance  : 40044 <- 40040
  descendants : 40040 -> 40044
```

> イベント ID、`ancestors` の内容、血縁の階層は現在の CelestialTree 内の実際のデータに依存し、数字は形式の例示にすぎない。

## 依存関係

- `celestialflow`（`TaskGraph`、`TaskExecutor`、`Observer`。イベント型は `celestialflow.observer` 由来）
- `celestialtree`（`Client`）
- `python-dotenv`
- 外部サービス：CelestialTree（HTTP ポートは利用可能である必要がある。gRPC ポートは `CTREE_TRANSPORT=grpc` の場合のみ必要）
