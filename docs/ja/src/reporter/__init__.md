# src/celestialflow/reporter/__init__.py

> 📅 最終更新日: 2026/11/26

`reporter` は CelestialFlow の**リモートレポートとタスク注入モジュール**です。フレームワーク内部の観測イベント、指標スナップショット、失敗情報をリモートサービスへプッシュし、拍に従ってリモートサービスから注入待ちのタスクと終了シグナルを取得します。

モジュールは 4 つの部分で構成されます：

| ファイル | 役割 |
|------|------|
| [`core_push.py`](./core_push.md) | `PushRecord` の 4 種類のレコード、`PushSpout`、`NullPushSpout`、`PushInlet`、`PushObserver`：イベント / スナップショット → HTTP プッシュ |
| [`core_snapshot.py`](./core_snapshot.md) | `SnapshotSink`、`SnapshotTicker`：拍ごとに指標を読み取り、周期的なスナップショットを生成 |
| [`core_inject.py`](./core_inject.md) | `InjectionTarget`、`InjectionTicker`：拍ごとにリモート注入を取得 |
| [`util_snapshot.py`](./util_snapshot.md) | `to_status_snapshot()`：`NodeMetrics` → 状態プッシュペイロードへの純粋な射影関数 |

## エクスポートシンボル

```python
__all__ = [
    "GraphEndRecord",
    "GraphStartRecord",
    "InjectionTarget",
    "InjectionTicker",
    "NullPushSpout",
    "PushInlet",
    "PushObserver",
    "PushRecord",
    "PushSpout",
    "SnapshotRecord",
    "SnapshotTicker",
    "TaskFailRecord",
]
```

| エクスポートシンボル | ソース | 説明 |
|---------|------|------|
| `GraphStartRecord` | `core_push.py` | グラフメタ情報のプッシュレコード |
| `GraphEndRecord` | `core_push.py` | セッションのオフライン通知レコード。フィールドを持たない |
| `TaskFailRecord` | `core_push.py` | タスク失敗のプッシュレコード |
| `SnapshotRecord` | `core_push.py` | グラフレベルの状態スナップショットのプッシュレコード |
| `PushRecord` | `core_push.py` | 4 種類のレコードのユニオン型 |
| `PushSpout` | `core_push.py` | バックグラウンドスレッド spout。レコード種別に応じて対応する HTTP エンドポイントを呼び出す |
| `NullPushSpout` | `core_push.py` | 空のプッシュ spout。レコードを消費したらそのまま破棄 |
| `PushInlet` | `core_push.py` | プッシュレコードの入口。レコードをバインド済みの spout へ送り込む |
| `PushObserver` | `core_push.py` | レポートのファサード：イベント / スナップショット → レコード。spout の起動 / 停止も管理 |
| `SnapshotTicker` | `core_snapshot.py` | 拍ごとに周期的な状態スナップショットを生成してプッシュ |
| `InjectionTarget` | `core_inject.py` | 注入対象プロトコル。`inject_tasks()` と `inject_terminations()` のみを要求 |
| `InjectionTicker` | `core_inject.py` | 拍ごとに `/api/pull_injection` からタスクと終了シグナルを取得 |

> `SnapshotSink`（`core_snapshot.py` のプロトコル）と `to_status_snapshot()`（`util_snapshot.py`）はパッケージレベルの `__init__.py` から再エクスポートされていません。必要な場合は `celestialflow.reporter.core_snapshot` / `celestialflow.reporter.util_snapshot` からそれぞれインポートしてください。

## データフロー

```mermaid
flowchart LR
    subgraph Obs["observer イベントソース"]
        E["GraphStartEvent<br/>GraphEndEvent<br/>TaskFailEvent"]
    end

    subgraph Tick["ticker 時間ソース"]
        C["TickClock<br/>基準周期"]
        HB["TickHub"]
        ST["SnapshotTicker<br/>tick_period=1"]
        IT["InjectionTicker<br/>tick_period=5"]
    end

    subgraph Rep["reporter"]
        PO["PushObserver<br/>on_event / push_snapshot"]
        PI["PushInlet"]
        PS["PushSpout<br/>バックグラウンドスレッド"]
        NS["NullPushSpout<br/>レコードを破棄"]
    end

    subgraph Remote["リモートサービス"]
        A1["POST /api/push_graph_meta"]
        A2["POST /api/push_error"]
        A3["POST /api/push_snapshot"]
        A4["POST /api/shutdown_session"]
        A5["GET /api/pull_injection"]
    end

    E --> PO
    C --> HB
    HB --> ST
    HB --> IT
    ST -->|push_snapshot| PO
    PO --> PI
    PI --> PS
    PI -.-> NS
    PS --> A1
    PS --> A2
    PS --> A3
    PS --> A4
    IT --> A5
    IT -->|tasks / terminations| G["InjectionTarget<br/>通常は TaskGraph"]
```

`PushObserver` は `GraphEndEvent` を受けると、先に終態スナップショットをエンキューし、次にオフライン通知をエンキューします。周期スナップショットは `SnapshotTicker` が主体的に `push_snapshot()` を呼び出し、両方の経路が同じ `PushInlet` / `PushSpout` を共有します。

## エンドポイント一覧

| メソッド | エンドポイント | トリガー元 | 主なペイロード |
|------|------|---------|---------|
| `POST` | `/api/push_graph_meta` | `GraphStartEvent` → `PushObserver` | セッション ID、グラフ名、グラフモード、起動時刻、DAG かどうか、ノード、エッジ、ソースノード、ノードメタ情報 |
| `POST` | `/api/push_error` | `TaskFailEvent` → `PushObserver` | セッション ID、`event_id`、ノード、タスクペイロード、例外型、例外メッセージ、タイムスタンプ |
| `POST` | `/api/push_snapshot` | `SnapshotTicker` の周期呼び出し、または `GraphEndEvent` の終態補追 | セッション ID、ノード状態スナップショット、送信時刻 |
| `POST` | `/api/shutdown_session` | `GraphEndEvent` → `PushObserver` | セッション ID のみ。サーバはこれを受けてセッションを終了済みとしてマークする |
| `GET` | `/api/pull_injection` | `InjectionTicker.on_tick()` | クエリパラメータ `session_id`。レスポンスには `tasks` と `terminations` を含む |

## 使用例

### プッシュレコードをオフラインで確認する

以下の例はレコード型と `NullPushSpout` を直接使い、HTTP セッションを確立しません：

```python
from celestialflow.reporter import (
    GraphStartRecord,
    NullPushSpout,
    PushInlet,
    SnapshotRecord,
)


class PrintSpout(NullPushSpout):
    def _handle_record(self, record) -> None:
        print(type(record).__name__)


spout = PrintSpout()
inlet = PushInlet().bind_spout(spout)
spout.start()
try:
    inlet.send(
        GraphStartRecord(
            graph="Demo",
            graph_mode="thread",
            start_time=0.0,
            is_dag=True,
            nodes=["A"],
            edges={"A": []},
            source_nodes=["A"],
            node_meta={"A": {}},
        )
    )
    inlet.send(SnapshotRecord(snapshot={"A": {"status": 2}}))
finally:
    spout.stop()
```

### グラフ実行エントリによる自動アセンブリ

本番コードでは通常、手動で組み立てる必要はありません。`TaskGraph.run(..., report=ReportConfig(...))` は `assembly.run_reporting_resources()` を介して `PushObserver`、`SnapshotTicker`、`InjectionTicker` を作成し、`TickClock` でグラフ自身の `tickers` に登録された拍 hub を駆動します：

```python
from celestialflow import ReportConfig, TaskExecutor, TaskGraph


def double(x: int) -> int:
    return x * 2


graph = TaskGraph(name="ReportedGraph")
worker = TaskExecutor("Worker", func=double)
graph.set_nodes([worker])

config = ReportConfig("http://127.0.0.1:5005")
graph.run({worker.get_name(): [1, 2, 3]}, report=config)
```

> この例は `127.0.0.1:5005` で利用可能なレポートサービスが存在することを前提としています。単一のプッシュが失敗してもトレースバックを出力してレコードを破棄するだけで、グラフの実行は中断されません。`run_async()` も同様に `report` を受け付けます。

## 注意事項

1. **プッシュ失敗は致命的ではない**：`PushSpout` のバックグラウンドスレッドはレコード単体のプッシュ例外を捕捉してトレースバックを出力し、そのレコードを破棄して後続のレコードを消費し続けます。
2. **セッション識別子は不透明**：`assembly` は `uuid4().hex` で `session_id` を生成し、プッシュ、オフライン通知、注入取得で共用します。呼び出し側はその形式を気にする必要はありません。
3. **終態スナップショットとオフライン通知の順序は固定**：両者は同じ `PushObserver` が `GraphEndEvent` で連続してエンキューするため、終態スナップショットが必ず先に送信されます。
4. **注入セッションは自己管理**：`InjectionTicker` は `start()` で HTTP セッションを確立し、`stop()` で閉じます。呼び出し側が別途管理する必要はありません。
5. **パッケージルートからはエクスポートされない**：`from celestialflow import PushInlet` は失敗します。`celestialflow.reporter` またはその具体的なサブモジュールからインポートしてください。
6. **グラフレベルのアセンブリ**：レポートと注入をアセンブリするのは `run_reporting_resources()`（`report=` 付きのグラフ実行からトリガーされる）だけです。単独のノードやレポートを有効化していないグラフはリモート通信を発生させません。
