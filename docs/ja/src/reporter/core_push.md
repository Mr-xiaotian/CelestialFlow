# src/celestialflow/reporter/core_push.py

> 📅 最終更新日: 2026/11/26

`core_push.py` は CelestialFlow の**プッシュチャネル**を定義します。グラフ起動、グラフ終了、タスク失敗、状態スナップショットをそれぞれ独立した不変レコードとして表現し、バックグラウンドスレッド `PushSpout` がレコード種別に応じて異なる HTTP エンドポイントを呼び出します。`PushObserver` はファサードとして、観測イベントをレコードに変換してエンキューします。

## コアオブジェクト

| オブジェクト | 型 | 責務 |
|------|------|------|
| `GraphStartRecord` | `frozen` + `slots` データクラス | グラフメタ情報のプッシュレコード |
| `GraphEndRecord` | `frozen` + `slots` データクラス | セッションのオフライン通知レコード。フィールドを持たない |
| `TaskFailRecord` | `frozen` + `slots` データクラス | タスク失敗のプッシュレコード |
| `SnapshotRecord` | `frozen` + `slots` データクラス | グラフレベルの状態スナップショットのプッシュレコード |
| `PushRecord` | 型エイリアス | 4 種類のレコードのユニオン型 |
| `PushSpout` | `BaseSpout` サブクラス | バックグラウンドでキューを消費し、レコード種別に応じて HTTP リクエストをプッシュ |
| `NullPushSpout` | `BaseSpout` サブクラス | 空実装。消費後すぐに破棄 |
| `PushInlet` | `BaseInlet` サブクラス | レコードをバインド済みの spout キューへ送り込む |
| `PushObserver` | `Observer` サブクラス | ファサード：イベント / スナップショット → レコード。spout の起動 / 停止も管理 |

## レコード型

```python
@dataclass(frozen=True, slots=True)
class GraphStartRecord:
    graph: str
    graph_mode: str
    start_time: float
    is_dag: bool
    nodes: list[str]
    edges: dict[str, list[str]]
    source_nodes: list[str]
    node_meta: dict[str, dict[str, Any]]


@dataclass(frozen=True, slots=True)
class GraphEndRecord: ...


@dataclass(frozen=True, slots=True)
class TaskFailRecord:
    event_id: int
    node: str
    task_json: Any
    error_type: str
    error_message: str
    ts: float


@dataclass(frozen=True, slots=True)
class SnapshotRecord:
    snapshot: dict[str, dict[str, Any]]


type PushRecord = GraphStartRecord | GraphEndRecord | TaskFailRecord | SnapshotRecord
```

| レコード | ソース | 説明 |
|------|------|------|
| `GraphStartRecord` | `GraphStartEvent` | グラフ名、グラフモード、起動時刻、DAG かどうか、ノード、エッジ、ソースノード、ノードメタ情報 |
| `GraphEndRecord` | `GraphEndEvent` | 「セッションのオフライン通知」のみを表す。セッション識別子は `PushSpout` が一律に付与し、レコード自体はフィールドを持たない |
| `TaskFailRecord` | `TaskFailEvent` | `task_json` は `to_persisted_payload(event.task)` で変換。`error_type` は例外クラス名、`error_message` は `str(exception)`、`ts` は現在の壁時計時刻 |
| `SnapshotRecord` | 周期スナップショットまたは終態スナップショット | ノード名から状態辞書へのマッピング |

## PushSpout

```python
class PushSpout(BaseSpout):
    def __init__(
        self,
        session_id: str,
        base_url: str,
        timeout: float = 3.0,
    ) -> None: ...
```

| パラメータ | 説明 |
|------|------|
| `session_id` | レポートのセッション識別子。各レコードに付与して送信。ワイヤ上のフィールド名は `session_id` |
| `base_url` | リモートサービスのベースアドレス。例：`http://127.0.0.1:5005` |
| `timeout` | 単一 HTTP リクエストのタイムアウト（秒）。デフォルト `3.0` |

ライフサイクル：

- `_before_start()`：再利用する `requests.Session` を作成します；
- `_after_stop()`：そのセッションを閉じてクリアします；
- spout が未起動の場合（`_session is None`）、`_push()` は即座に戻り、レコードは黙って破棄されます。

### プッシュディスパッチテーブル

```mermaid
flowchart LR
    Q["PushRecord キュー"] --> M{"isinstance でマッチ"}
    M -->|GraphStartRecord| A1["POST /api/push_graph_meta"]
    M -->|GraphEndRecord| A2["POST /api/shutdown_session"]
    M -->|TaskFailRecord| A3["POST /api/push_error"]
    M -->|SnapshotRecord| A4["POST /api/push_snapshot"]
    A1 -->|非 2xx| E["ReporterError"]
    A2 -->|非 2xx| E
    A3 -->|非 2xx| E
    A4 -->|非 2xx| E
```

| レコード | エンドポイント | リクエストボディのフィールド | 失敗時の例外 |
|------|------|-----------|---------|
| `GraphStartRecord` | `/api/push_graph_meta` | `session_id`、`graph`、`graph_mode`、`start_time`、`is_dag`、`nodes`、`edges`、`source_nodes`、`node_meta` | `ReporterError("Failed to push graph meta: <status>")` |
| `GraphEndRecord` | `/api/shutdown_session` | `session_id` | `ReporterError("Failed to notify shutdown: <status>")` |
| `TaskFailRecord` | `/api/push_error` | `session_id`、`event_id`、`node`、`task_json`、`error_type`、`error_message`、`ts` | `ReporterError("Failed to push error: <status>")` |
| `SnapshotRecord` | `/api/push_snapshot` | `session_id`、`snapshot`、`timestamp`（送信時の `time.time()`） | `ReporterError("Failed to push snapshot: <status>")` |

> `ReporterError` は `BaseSpout` のバックグラウンドループが捕捉してトレースバックを出力し、スレッドを**終了させません**。該当レコードは破棄され、後続のレコードはプッシュされ続けます。

## NullPushSpout

`NullPushSpout` は `PushSpout` の空実装です。`_handle_record()` は即座に `return None` を返し、HTTP セッションを確立せず、リクエストも送りません。ネットワークを必要とせず「エンキューセマンティクス」だけが必要なシナリオ（テストやプレースホルダなど）に使用します。

```python
class NullPushSpout(BaseSpout):
    def _handle_record(self, _record: PushRecord) -> None:
        return None
```

## PushInlet

`PushInlet` は `BaseInlet` のみを継承します：

- `bind_spout(spout)` で spout をバインドする；
- `send(record)` で 1 つの `PushRecord` を spout キューへ送り込む；
- イベントの変換は担当しない。イベントからレコードへのマッピングは `PushObserver` が行う。

## PushObserver

```python
class PushObserver(Observer):
    def __init__(
        self,
        session_id: str,
        base_url: str,
        metrics_view: MetricsView,
        timeout: float = 3.0,
    ) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_event(self, event: Event) -> None: ...
    def push_snapshot(self, snapshot: dict[str, dict[str, Any]]) -> None: ...
```

| パラメータ | 説明 |
|------|------|
| `session_id` | レポートのセッション識別子。レコードと合わせてサーバへ送信 |
| `base_url` | リモートサービスのベースアドレス |
| `metrics_view` | 指標の読み取り専用ビュー。グラフ終了時に終態スナップショットを補追するために使用 |
| `timeout` | 単一プッシュリクエストのタイムアウト（秒）。デフォルト `3.0` |

構築時に `PushSpout` を作成して `PushInlet` をバインドします。`start()` / `stop()` は spout へそのまま委譲されます。

### イベントマッピング

| イベント | 生成されるレコード | 説明 |
|------|-----------|------|
| `GraphStartEvent` | `GraphStartRecord` | グラフメタ情報、ノード / エッジ / ソースノード、ノードメタ情報 |
| `GraphEndEvent` | `SnapshotRecord` → `GraphEndRecord` | 先に終態スナップショットを補追し、次にセッションのオフラインを通知する。サーバはオフラインを受信するとセッションを終了済みとしてマークするが、セッションデータとエラー格納庫は保持される |
| `TaskFailEvent` | `TaskFailRecord` | 失敗タスクの情報と例外サマリ |
| その他のイベント | なし | `case _: pass` で黙って無視 |

> `GraphEndEvent` の 2 つのレコードは**同じハンドラ内で連続してエンキュー**されるため、終態スナップショットが必ず `shutdown_session` より先に送信され、観測者の登録順序に依存しません。

### ticker からの利用

`push_snapshot(snapshot)` は観測イベントに依存せず、`SnapshotTicker` が拍ごとに呼び出します。スナップショットを `SnapshotRecord` に包んでエンキューするだけで、ネットワーク IO は行いません。

## 使用例

### `PushObserver` でイベントを処理する

`start()` していない場合はネットワークリクエストを発行せず、レコードはキューに残るためオフラインで確認できます：

```python
from celestialflow.observer import GraphEndEvent, GraphStartEvent, MetricsObserver
from celestialflow.reporter import PushObserver

metrics = MetricsObserver()
observer = PushObserver(
    session_id="demo-session",
    base_url="http://127.0.0.1:5005",
    metrics_view=metrics,
)

observer.on_event(
    GraphStartEvent(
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
observer.on_event(GraphEndEvent(graph="Demo", end_time=1.0, elapsed=1.0))

queue = observer._spout.get_queue()  # デモ / テスト専用。本番コードでは内部フィールドにアクセスしないこと
print(type(queue.get()).__name__)    # GraphStartRecord
print(type(queue.get()).__name__)    # SnapshotRecord
print(type(queue.get()).__name__)    # GraphEndRecord
```

### レコードと `NullPushSpout` を直接使う

```python
from celestialflow.reporter import (
    GraphStartRecord,
    NullPushSpout,
    PushInlet,
    SnapshotRecord,
    TaskFailRecord,
)


class PrintSpout(NullPushSpout):
    """レコード種別を出力するが、HTTP リクエストは送信しない。"""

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
    inlet.send(
        TaskFailRecord(
            event_id=2,
            node="A",
            task_json=1,
            error_type="ValueError",
            error_message="bad value",
            ts=1.0,
        )
    )
    inlet.send(SnapshotRecord(snapshot={"A": {"status": 2}}))
finally:
    spout.stop()
```

出力（順序はエンキュー順と一致）：

```text
GraphStartRecord
TaskFailRecord
SnapshotRecord
```

## 注意事項

1. **レコードは不変**：すべてのレコードは `frozen=True, slots=True` のデータクラスであり、構築後は変更できません。送信スレッドは読み取るだけです。
2. **プッシュ失敗はレコードを失う**：現在リトライキューはありません。単一の失敗はトレースバックを出力して破棄されるだけです。
3. **セッションは spout が管理**：`PushSpout` は `start()` 時に `requests.Session` を作成し、`stop()` 時に閉じます。呼び出し側はその内部セッションを再利用しないでください。
4. **レコード順序はキュー順序**：`BaseSpout.stop()` は終了シグナルをキューの末尾に入れるため、`stop()` 呼び出し前にエンキューされたレコードは先に処理し終わります。
5. **`push_snapshot` はネットワーク IO を行わない**：スナップショットを `SnapshotRecord` に包んでエンキューするだけで、実際の送信は `PushSpout` のバックグラウンドスレッドで行われます。
6. **グラフ終了の順序は固定**：終態スナップショットとオフライン通知は同じ `PushObserver` が連続してエンキューするため、順序は `assembly` の観測者登録順序に依存しません。
