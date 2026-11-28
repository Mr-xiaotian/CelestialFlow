# CelestialFlow —— 軽量で並列処理可能なグラフ構造ベースの Python タスクスケジューリングフレームワーク

> 📅 最終更新日: 2026/11/28

<p align="center">
  <img src="https://raw.githubusercontent.com/Mr-xiaotian/CelestialFlow/main/img/logo.png" width="1080" alt="CelestialFlow Logo">
</p>

<p align="center">
  <a href="https://pypi.org/project/celestialflow/"><img src="https://badge.fury.io/py/celestialflow.svg"></a>
  <a href="https://pepy.tech/projects/celestialflow"><img src="https://static.pepy.tech/personalized-badge/celestialflow?period=total&units=INTERNATIONAL_SYSTEM&left_color=BLACK&right_color=GREEN&left_text=downloads"></a>
  <a href="https://pypi.org/project/celestialflow/"><img src="https://img.shields.io/pypi/l/celestialflow.svg"></a>
  <a href="https://pypi.org/project/celestialflow/"><img src="https://img.shields.io/pypi/pyversions/celestialflow.svg"></a>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Task%20Graph-DAG-blueviolet">
  <img src="https://img.shields.io/badge/Workflow-Orchestrator-7c3aed">
  <img src="https://img.shields.io/badge/Event%20Tracing-CelestialTree-0ea5e9">
</p>

<p align="center">
  <a href="https://github.com/Mr-xiaotian/CelestialFlow/blob/main/README.md">中文</a> | <a href="https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/en/README.md">English</a> | <a href="https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/ja/README.md">日本語</a>
</p>

**CelestialFlow** は、**複雑な依存関係**、**柔軟な実行モデル**、**クロスデバイス実行**、**観測可能な実行チェーン** を必要とする中〜大規模 Python タスクシステムに適した、軽量でありながら完全な機能を備えたグラフ構造ベースの Python タスクフローフレームワークです。

- Airflow/Dagster と比較して、より軽量でより迅速に開始できます
- multiprocessing/threading と比較して、より構造化されており、loop / complete graph などの複雑な依存パターンを直接表現できます

フレームワークの基本単位は **タスクノード**（内部基底クラス `BaseTaskNode` を統一継承）で、現在は3種類の具体的なノード実装を公開しており、独立して実行することも、互いに接続してグラフにすることもできます：

* **TaskExecutor** — 汎用タスクエグゼキュータ
* **TaskSplitter** — 1つの入力を複数のサブタスクに分割
* **TaskRouter** — 条件に応じてタスクを異なる下流にルーティング

3つのノードはすべて以下の実行モードをサポートします：

* **リニア（serial）**
* **マルチスレッド（thread）**
* **コルーチン（async）**

`TaskExecutor` はカスタムスキップ関数（タスクの重複排除に利用可能）、失敗リトライ、キュー上限、複数実行モードの切り替えをサポートし、単独で使用しても十分に便利です。

ノード間は **TaskGraph** を介して相互に接続され、上流と下流の依存関係を持つタスクグラフを形成します。下流ノードは上流の実行完了結果を自動的に入力として受け取り、明示的なデータフローを形成します。TaskGraph は `TaskChain` / `TaskCross` / `TaskGrid` / `TaskLoop` / `TaskWheel` / `TaskComplete` などの事前定義トポロジー構造も提供し、一般的な依存パターンを迅速に構築できます。

グラフレベルでは、`graph_mode` でグラフ内全ノードの動作方式を統一制御します：

* **リニア（serial layout）**：現在のノードの実行が完了してから次のノードを開始（下流ノードは事前にタスクを受け取れますが、すぐには実行されません）。
* **マルチスレッド（thread layout）**：現在のノードはメインプロセスの独立スレッドで起動。I/O 集中型タスクや pickle 化できない関数（lambda など）に適しています。
* **コルーチン（async layout）**：現在のノードはコルーチン方式で起動。I/O 集中型非同期タスクに適しています。

`graph_mode` × `execution_mode` で合計9種類の実行モードを構成でき、ほとんどのシナリオをカバーします。

TaskGraph は完全な**有向グラフ構造（Directed Graph）**を構築でき、従来の有向非巡回グラフ（DAG）だけでなく、**ツリー（Tree）**、**循環（loop）**、**完全グラフ（Complete Graph）** 形式のタスク依存関係も柔軟に表現できます。

実行とスケジューリングに加え、CelestialFlow は **CelestialTree（略称: ctree）イベントトレーシングシステム** を導入し、各タスクとその派生動作（成功、失敗、リトライ、分割、ルーティングなど）に明確な因果関係を記録します。ctree を活用することで、任意の初期タスクから出発して、TaskGraph 内での伝播経路と実行軌跡を完全に復元でき、タスクシステムの完全な**追跡、分析、説明**が可能になります。3.2.4 以降、`ctree` はデフォルトでローカルの超簡易実装を使用し、`celestialtree` 外部パッケージへの強制依存はありません。gRPC によるリモート追跡機能が必要な場合は、追加でインストールできます。

これに基づき、CelestialFlow はイベント追跡、状態レポート、永続化再生などの機能を提供します。Web 可視化インターフェースは独立プロジェクト [celestialflow-web](https://github.com/Mr-xiaotian/celestialflow-web) が提供し、両者は HTTP プロトコルで連携します。

## プロジェクト構造（Project Structure）

```mermaid
flowchart LR

    %% ===== TaskGraph =====
    subgraph TG[TaskGraph]
        direction LR

        S1[TaskExecutor A]
        S2[TaskSplitter B]
        S3[TaskExecutor C]
        S4[TaskRouter D]

        S1 --> S2 --> S3 --> S1
        S1 --> S4

    end

    %% TaskGraph 外枠を美化
    style TG fill:#e8f2ff,stroke:#6b93d6,stroke-width:2px,color:#0b1e3f,rx:10px,ry:10px

    %% 統一美化形式
    classDef blueNode fill:#ffffff,stroke:#6b93d6,rx:6px,ry:6px;

    %% TaskNodes を美化
    class S1,S2,S3,S4 blueNode;

    %% ===== Links =====
    TG --> CFB[CelestialFlow Web]
    CFB --> TG

    style CFB fill:#ffeaf0,stroke:#d66b8c,stroke-width:2px,rx:10px,ry:10px

```

## クイックスタート（Quick Start）

CelestialFlow のインストール：

```bash
# `uv` での依存関係と環境管理を推奨
uv pip install celestialflow

# ただし `pip` も直接使用可能
pip install celestialflow
```

CelestialFlow のコアスケジューリング、観測可能性、永続化機能のみを使用する場合、上記のインストールで十分です。

CelestialTree イベント追跡機能も有効にする必要がある場合は、**追加で** `celestialtree` をインストールする必要があります：

```bash
# 公開パッケージ使用者向け
uv pip install celestialtree

# クローンしたリポジトリの開発者/コントリビューター向け
uv sync --group dev
```

シンプルな実行可能コード：

```python
from celestialflow import TaskExecutor, TaskGraph


def add(task):
    x, y = task
    return x + y


def square(x):
    return x**2


if __name__ == "__main__":
    # 2つのタスクノードを定義
    executor_1 = TaskExecutor(
        name="Adder",
        func=add,
        execution_mode="thread",
        max_workers=4,
    )
    executor_2 = TaskExecutor(
        name="Squarer",
        func=square,
        execution_mode="thread",
        max_workers=4,
    )

    # タスクグラフ構造を構築
    graph = TaskGraph(name="DemoGraph", graph_mode="thread")
    graph.set_nodes(nodes=[executor_1, executor_2])
    graph.connect([executor_1], [executor_2])

    # タスクを初期化して起動
    graph.run({"Adder": [(1, 2), (3, 4), (5, 6)]})
```

.ipynb では実行しないでください。

👉 完全なクイックスタートを確認するには、[Quick Start](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/quick_start.md) をご覧ください。

## 詳細資料（Further Reading）

フレームワークの全体構造とコアコンポーネントを理解したい場合、以下の参考ドキュメントが役立ちます：

- [BaseTaskNode.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/node/core_node.md)
- [TaskExecutor.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/node/core_nodes.md)
- [TaskGraph.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/graph/core_graph.md)
- [MetricsObserver.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/observer/core_metrics.md)
- [TaskQueue.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/runtime/core_queue.md)
- [ReportConfig.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/runtime/core_config.md)
- [TaskStructure.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/graph/core_structure.md)
- [Observer.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/observer/core_observer.md)
- [Go Worker.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/other/go_worker.md)

推奨読書順序：

```mermaid
flowchart TD
    classDef core fill:#e6efff,stroke:#3b82f6,color:#1e3a8a;
    classDef runtime fill:#e9f8ef,stroke:#22c55e,color:#14532d;
    classDef structure fill:#fff6e6,stroke:#f59e0b,color:#78350f;
    classDef execution fill:#f3e8ff,stroke:#a855f7,color:#581c87;

    BTN[BaseTaskNode.md] --> TE[TaskExecutor.md] --> TG[TaskGraph.md]
    TE --> OB[Observer.md]
    TE --> TME[MetricsObserver.md]

    TG --> TQ[TaskQueue.md]
    TG --> TRC[ReportConfig.md]
    TG --> TSR[TaskStructure.md]

    TG --> GW[Go Worker.md]

    class BTN,TE,TG core;
    class TME runtime;
    class TSR structure;
    class TQ,GW execution;
    class TRC execution;
```

以下 8 篇は補足資料として参照できます：

- [UtilTypes.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/runtime/util_types.md)
- [UtilErrors.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/runtime/util_errors.md)
- [UtilFormat.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/runtime/util_format.md)
- [Lifecycle.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/persist/core_lifecycle.md)
- [Log.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/persist/core_log.md)
- [Ticker.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/ticker/core_ticker.md)
- [Reporter.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/reporter/core_push.md)
- [Assembly.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/assembly/core_run.md)

完全なケースを通じてフレームワークの動作を理解したい場合は、TaskGraph を使ってゼロからプロジェクトを構築するこのチュートリアルを参照してください：

[📘 ケースチュートリアル](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/tutorial.md)

バージョン 3.0.7 で追加された ctree_client とその機能に興味がある場合は、こちらをご覧ください：

[📚 CelestialTreeClient](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/other/ctree_client.md)

さらに多くのデモコードを実行できます。各デモファイルとそのデモ関数の説明は以下に記載されています：

[🎮 demo/ 概要](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/demo/README.md)

テストコードを実行したい場合は、まず以下のドキュメントを確認してください：

[🧪 tests/ 概要](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/tests/README.md)

ベンチマーク内容を確認したい場合、これらのデータはフレームワークの設計上の意思決定の一部の根拠にもなっています：

[⚡ bench/ 概要](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/bench/README.md)

## 環境要件（Requirements）

**CelestialFlow** は Python 3.12+ ベースで、デフォルトのランタイムは最小限のコアコンポーネントのみに依存します。

| 依存パッケージ           | 説明 |
| ----------------- | ---- |
| **Python ≥ 3.12**  | 実行環境、3.12 以上のバージョンを推奨 |
| **requests**      | HTTP クライアントライブラリ、タスク状態レポートとリモート呼び出しに使用 |

- `tqdm` はデフォルトのランタイム依存ではなくなりました（3.2.7 以降削除）。demo で `TaskProgress` プログレスバーを体験したい場合は、手動で `uv pip install tqdm` を実行してください。
- `celestialtree` も**必須依存ではなくなりました**（3.2.4 以降）：イベント追跡はデフォルトでローカルの超簡易実装を使用し、外部依存ゼロで実行できます。gRPC によるリモート追跡機能が必要な場合は、追加で `celestialtree` をインストールするか、ソースリポジトリで `uv sync --group dev` を実行してください。
- 旧バージョンの demo / bench の Redis ノードは 3.2.4 で削除され、本プロジェクトのランタイムは Redis に依存しません。

- 可視化 Web サービスを使用する必要がある場合は、独立プロジェクト [celestialflow-web](https://github.com/Mr-xiaotian/celestialflow-web) をインストールし、`celestialflow-web --host 0.0.0.0 --port 5000` を実行してください。

## ファイル構造（File Structure）

```
📁 CelestialFlow	(769MB 928KB 138B)
    📁 bench           	(361KB 634B)
        📁 [1項除外のディレクトリ]                  	(236KB 964B)
        🐍 bench_datastructures.py          	(6KB 690B)
        🐍 bench_execution_mode.py          	(2KB 707B)
        🐍 bench_funnel_vs_lock.py          	(21KB 885B)
        🐍 bench_futures_memory.py          	(2KB 269B)
        🐍 bench_gil_vs_nogil.py            	(10KB 524B)
        🐍 bench_graph_mode.py              	(8KB 723B)
        🐍 bench_hash.py                    	(7KB 67B)
        🐍 bench_hash_container.py          	(3KB 1009B)
        🐍 bench_hash_memory.py             	(3KB 655B)
        🐍 bench_http_grpc.py               	(2KB 515B)
        🐍 bench_ipc_queue.py               	(7KB 104B)
        🐍 bench_lock_overhead.py           	(9KB 421B)
        🐍 bench_mpqueue_vs_shared_memory.py	(13KB 127B)
        🐍 bench_observer.py                	(6KB 657B)
        🐍 bench_persist_spout.py           	(4KB 109B)
        🐍 bench_queue.py                   	(5KB 857B)
        🐍 bench_requests.py                	(6KB 813B)
        🐍 bench_tqdm.py                    	(1KB 235B)
        🐍 bench_utils.py                   	(543B)
    📁 demo            	(819KB 210B)
        📁 [4項除外のディレクトリ]   	(759KB 220B)
        🐍 demo_ctree.py     	(6KB 985B)
        🐍 demo_executor.py  	(1KB 557B)
        🐍 demo_funnel.py    	(2KB 286B)
        🐍 demo_graph.py     	(2KB 481B)
        🐍 demo_network.py   	(3KB 756B)
        🐍 demo_nodes.py     	(3KB 770B)
        🐍 demo_observer.py  	(2KB 445B)
        🐍 demo_redis.py     	(8KB 808B)
        🐍 demo_skip_dedup.py	(6KB 271B)
        🐍 demo_structure.py 	(8KB 59B)
        🐍 demo_utils.py     	(5KB 215B)
        🐍 demo_web.py       	(8KB 501B)
    📁 docs            	(2MB 875KB 757B)
        📁 en[折り畳み]   	(936KB 498B)
        📁 ja[折り畳み]   	(1MB 55KB 767B)
        📁 zh-CN[折り畳み]	(907KB 516B)
    📁 experiments     	(7KB 677B)
        📁 [1項除外のディレクトリ]       	(4KB 656B)
        🐍 experiment_networkx.py	(1KB 908B)
        🐍 experiment_tqdm.py    	(1KB 137B)
    📁 img             	(5MB 871KB 242B)
        📷 file_structure.svg  	(4MB 918KB 1000B)
        📷 logo(old).png       	(836KB 542B)
        📷 logo.png            	(122KB 747B)
        📷 scc_condensation.svg	(17KB 1B)
    📁 src             	(1MB 727KB 802B)
        📁 celestialflow[折り畳み]	(1MB 708KB 40B)
        📁 [1項除外のディレクトリ]      	(19KB 762B)
    📁 tests           	(3MB 831KB 542B)
        📁 assembly[折り畳み] 	(82KB 902B)
        📁 benchmark[折り畳み]	(100KB 208B)
        📁 funnel[折り畳み]   	(119KB 944B)
        📁 graph[折り畳み]    	(1MB 35KB 294B)
        📁 node[折り畳み]     	(710KB 500B)
        📁 observer[折り畳み] 	(242KB 1018B)
        📁 persist[折り畳み]  	(319KB 306B)
        📁 reporter[折り畳み] 	(253KB 84B)
        📁 runtime[折り畳み]  	(328KB 572B)
        📁 ticker[折り畳み]   	(148KB 268B)
        📁 [3項除外のディレクトリ]  	(536KB 268B)
        🐍 conftest.py      	(2KB 298B)
    📁 [12項除外のディレクトリ]	(754MB 376KB 280B)
    ❓ .env            	(484B)
    ❓ .gitignore      	(1KB 315B)
    📝 AGENTS.md       	(2KB 800B)
    ❓ LICENSE         	(1KB 65B)
    ❓ Makefile        	(149B)
    ⚙️ pyproject.toml  	(2KB 624B)
    📝 README.md       	(17KB 908B)
    🔒 uv.lock         	(126KB 841B)
```
<p align="center">
  <em>celestial-flow 3.3.5</em>
</p>

（このビューは、私の別プロジェクト [CelestialVault](https://github.com/Mr-xiaotian/CelestialVault) の inst_file.FileTree.print_tree() によって生成されました。画像への変換は [Carbon](https://carbon.now.sh) を使用しています。）

## バージョン履歴（Version Log）
- 3.3.5
  - feat:
    - [IMPORTANT] lifecycle の sqlite に `event` と `parent_evnet` の 2 つのテーブルを追加
      - 外部の `celestiaftree` がない状況でもイベントの因果関係を記録するため
    - `graph` と `node` の両方で `add_ticker` により自主的に `Ticker` を追加でき、さらに `*.run` に `interval` を新設して `TickerClock` の基本間隔を制御できるようにした
    - `clone_executor` を `clone_node` に改名し、任意の node をクローンできるようにした
  - refactor:
    - [IMPORTANT] `ticker` 全体を大幅にリファクタリング
      - 現在 `TickerHub` は `Ticker` を継承しており、両者とも計時を担当せず、別個の `TickerClock` が計時と `Ticker` の起床を担当する
    - 2 つのランタイム制御関数 `run_graph_resources/run_node_resources` を `run_local_resources/run_reporting_resources` に改名し、使用シーンにより適合させた
    - `observer/ticker` に `start/end` メソッドを追加し、リソースの起動と停止を制御できるようにした
    - 関連する `spout/inlet` を統一的に管理する `PushObserver` を追加
      - 前バージョンの `log` と `lifecycle` のように
    - graph 終了時の最後の 1 回の snapshot 報告を処理するために snapshot ticker に無理に `observer` 特性を付与するのをやめ、代わりに push observer 内で自主的に `MetricObserver` を呼び出して報告を完了するようにした
    - `TaskInputEvent` イベントに `parent_ids` 属性を追加
    - lifecycle の既存の `records` テーブルを `status` に改名し、既存の `event_id` 属性を `input_event_id` と `currect_event_id` に分割
  - fix:
    - 新たに引数が追加されたことで bench 関数が実行できなくなっていた問題を修正
  - chore:
    - `celestialtree` ライブラリを使用して外部でイベントを記録する方法を示す `demo_ctree` を追加
    - `bench_graph_mode` に `bench_graph_3` を追加し、新しい `clone_node` を紹介

過去のログの詳細は以下をご覧ください：

[change_log.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/change_log.md)

## Star 履歴トレンド（Star History）

プロジェクトに興味があれば、スターを付けていただけると嬉しいです。質問や提案がある場合は、[Issues](https://github.com/Mr-xiaotian/CelestialFlow/issues) や [Discussion](https://github.com/Mr-xiaotian/CelestialFlow/discussions) でお知らせください。

![Star History Chart](https://api.star-history.com/svg?repos=Mr-xiaotian/CelestialFlow&type=Date)

## ライセンス（License）
This project is licensed under the MIT License - see the [LICENSE](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/LICENSE) file for details.

## 作者（Author）
Author: Mr-xiaotian
Email: mingxiaomingtian@gmail.com
Project Link: [https://github.com/Mr-xiaotian/CelestialFlow](https://github.com/Mr-xiaotian/CelestialFlow)
