# demo/demo_nodes.py

> 📅 最終更新日: 2026/11/26

## 目標

CelestialFlow における構造型特殊ノードの使用方法をデモする：`TaskSplitter`（タスク分割）と `TaskRouter`（タスクルーティング）、および複数の `TaskExecutor` ノード間の協調。循環依存、バッチ分割、条件分岐などのグラフ構造能力を示す。

## デモシナリオ

### `demo_splitter_0`
クローラーワークフローのシミュレーション：

```mermaid
flowchart TD
    GenURLs["GenURLs<br/>URL リストを生成"] -->|直接出力| Logger["Logger<br/>クロール情報を記録"]
    GenURLs -->|直接出力| Splitter["Splitter<br/>URL リストを単一 URL に分割"]
    Splitter -->|単一 URL| Downloader["Downloader<br/>リソースをダウンロード"]
    Splitter -->|単一 URL| Parser["Parser<br/>新しい URL を解析"]
    Parser -.->|ループバック| GenURLs
```

- `GenURLs` → URL リストを生成
- `Logger` → クロール情報を記録
- `Splitter` → URL リストを単一 URL に分割
- `Downloader` → リソースをダウンロード
- `Parser` → 新しい URL を解析し、`GenURLs` にループバック

**グラフ構造**：循環グラフ（`Parser → GenURLs`）

### `demo_splitter_1`
大規模データパッケージ分割のデモ：入力 `[range(5_000)]` は単一タスクにラップされて `TaskSplitter("Splitter", no_op)` に渡され、下流の `Process` が 1 つずつ受信して処理するため、一度に大量のタスクをメモリにロードするのを回避する。このシナリオは現在 `__main__` から呼び出されていない。

> 規模をより大きな値ではなく `5_000` としているのは、各タスクが lifecycle レコードを書き込み（SQLite 単一コミットで約 6k 件/秒）、spout の収尾待ち上限が 5 秒であるため。

### `demo_router_0`
`TaskRouter` が偶奇性に基づいてタスクを異なる下流ノードに振り分けるデモ。

```mermaid
flowchart LR
    Origin["Origin<br/>sleep_1"] -->|"n"| Router["Router<br/>router=router_even"]
    Router -->|偶数 n % 2 == 0| StageA["StageA<br/>thread | 2 workers"]
    Router -->|奇数 n % 2 != 0| StageB["StageB<br/>thread | 2 workers"]
```

ルーティングロジック：`Origin` ステージは入力整数をそのまま出力するだけであり、`TaskRouter` は `router_even(n) -> dict[str, int]` を保持し、その `func` が偶奇性に基づいてターゲット名からタスクへのマッピングを返し、フレームワークはこれに基づいて元のタスクを `StageA`（偶数）または `StageB`（奇数）に振り分ける。

## 主要設定

- `demo_splitter_0`：`TaskExecutor`（`GenURLs` / `Logger` / `Downloader` / `Parser`）はいずれも `max_workers=4` を設定し、`TaskSplitter("Splitter", no_op)` の分割関数は `no_op`；その後 `graph.set_graph_mode("thread")` と `graph.set_node_execution_mode("thread")` により全体を `"thread"` モードに統一設定する
- `demo_splitter_1`：`TaskSplitter("Splitter", no_op)` が分割を担い、`Process` は `execution_mode="thread"`、`max_workers=50` を使用し、全体を `TaskChain` で連結する
- `demo_router_0`：`Origin` / `StageA` / `StageB` はいずれも `execution_mode="thread"`（`max_workers=4` / `2` / `2`）を使用し、`Router` は `TaskRouter` ノード
- ソースコードは `set_ctree()` を呼び出しておらず、イベントは既定で `LocalEventClient` を通る

## 発生しうる問題

1. **長時間実行**：`demo_splitter_0` の各ステージには 4〜6 秒のランダム sleep が含まれ、完全な実行には 1 分以上かかる可能性がある。
2. **ループバックを含み、自動的に終了しない可能性がある**：`demo_splitter_0` には `Parser → GenURLs` のループバックが存在し、`graph.run(..., if_put_signal=False)` は自動終了シグナルを注入しない。一部の URL は新しいタスクを生成し続けてループするため、**Ctrl+C** による手動終了を推奨する。
3. **アサーションなし**：デモスクリプトであり、結果の正確性は検証しない。
4. **`demo_splitter_1` の規模は制限される**：`range(5_000)` は 5,000 個の下流タスクに分割され、各タスクが lifecycle レコードを書き込むため、所要時間はディスク I/O に依存する。

## 実行方法

```bash
# デフォルトデモ（demo_splitter_0）を実行
python demo/demo_nodes.py

# __main__ を変更した後、他のシナリオを実行可能
# 例：demo_splitter_0() を demo_router_0() に置き換え
```

> **注意**：現在の `__main__` は `demo_splitter_0()` のみを呼び出す。`demo_splitter_1()` は呼び出されておらず、`demo_router_0()` はソース内でコメントアウトされているため、実行するには `__main__` 内で手動で呼び出すか、コメントを解除する必要がある。

## 期待される動作

ソースコードはどのノードにも `PrintObserver` を登録しておらず、`print` 文もないため、ターミナルにはフレームワーク自身の実行ログのみが表示され、**タスクごとの明細は出力されない**。

### `demo_splitter_0`（クローラーワークフロー）

`GenURLs` が URL タプルを生成すると、それが `Logger` と `Splitter` の両方に送られる。`Splitter` は `no_op` でタプルを単一 URL に分割し、それぞれを `Downloader` と `Parser` に渡す。`Parser` の結果は `GenURLs` にループバックする。循環を含み終了シグナルを注入しないため、プロセスは通常自ら終了せず、**Ctrl+C** が必要になる。各 `*_sleep` 関数は 4〜6 秒ランダムに待機し、完全な実行には 1 分以上かかる可能性がある。

### `demo_router_0`（偶奇ルーティング）

`Origin` は `sleep_1` で `range(20)` の整数をそのまま返す。`Router` は `router_even` を呼び出し、偶数のタスクは `StageA` へ、奇数のタスクは `StageB` へ進む。このグラフは DAG であり、`graph.run(...)` は既定の `if_put_signal=True` を使用するため、20 個のタスクを処理すると自動的に終了する。

### `demo_splitter_1`（大規模データ分割）

`[range(5_000)]` は単一タスクとして `Splitter` に入り、5,000 個の整数に分割されて `Process`（`no_op`）で処理される。ここでもタスクレベルの出力はない。

## 依存関係

- `celestialflow`（`TaskGraph`、`TaskExecutor`、`TaskChain`、`TaskSplitter`、`TaskRouter`）
- `demo_utils`
