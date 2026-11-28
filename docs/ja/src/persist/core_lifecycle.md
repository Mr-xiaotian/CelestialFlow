# src/celestialflow/persist/core_lifecycle.py

> 📅 最終更新日: 2026/11/26

`persist/core_lifecycle.py` はタスクライフサイクル（Lifecycle）の永続化を担当します：タスクのライフサイクル全体における状態変化（pending → success / failed / skipped、およびリトライ回数の更新）を記録すると同時に、各ライフサイクルイベント自体とその親辺の血縁をイベント台帳へ書き込み、最終的に `lifecycles/` ディレクトリ下の SQLite データベースファイルへ永続化します。

中核コンポーネントはレコード型 `InsertRecord` / `PromoteSuccessRecord` / `PromoteFailedRecord` / `UpdateRetryRecord` / `PromoteSkippedRecord` / `InsertTerminationInputRecord` / `InsertTerminationMergeRecord`、リスナー `LifecycleSpout`、入口 `LifecycleInlet`、観測者ファサード `LifecycleObserver` です。

データベースは 2 種類のデータに分かれます:

- **状態スナップショット**（`status` テーブル）：`input_event_id` で 1 つのタスクを識別し、その現在の `status`、結果 / エラー情報、リトライ回数を保存します；`current_event_id` はその状態に対応する最新イベントを指します；
- **イベント台帳**（`events` + `event_parents` テーブル）：すべてのライフサイクルイベントとイベント間の親子関係（血縁）を不変に記録します。

## アーキテクチャ設計

### データフロー

```mermaid
flowchart LR
    subgraph EventLayer["観測者層"]
        Hub[ObserverHub] -->|on_event| Obs[LifecycleObserver]
        Obs -->|LifecycleRecord を構築| Inlet[LifecycleInlet]
    end
    Inlet -->|send record| Queue[queue.Queue]
    Queue -->|バックグラウンドスレッドポーリング| Spout[LifecycleSpout._handle_record]
    Spout -->|イベント台帳| Events[(events / event_parents)]
    Spout -->|状態スナップショット| Status[(status)]
    Events --- DB[lifecycles/**/*.sqlite3]
    Status --- DB
```

システムは **プロデューサー-コンシューマー** パターンを採用しています：

1. **LifecycleObserver（観測者 + 変換器）**：`Observer` を継承し、`on_event()` で観測イベントを対応するレコード dataclass に変換し、`LifecycleInlet.send()` でスレッドセーフなキューに入れます；同時に spout の `start()` / `stop()` を担当し `db_path` を公開します。
2. **LifecycleInlet（レコード入口）**：`BaseInlet` のみを継承し、型付きの `send(record)` を提供します。イベントを直接消費せず、データベースも操作しません。
3. **LifecycleSpout（コンシューマー）**：`BaseSpout` を継承し、独立したバックグラウンドスレッドで動作し、レコードの具体的な型に応じてイベント台帳を書き込み、`status` 状態スナップショットを進めます。

## レコード型

すべてのレコードは `frozen=True, slots=True` の読み取り専用 dataclass であり、`match` で型ごとにディスパッチできます。レコード内の `node` はイベント台帳と状態行のノード列を埋めるために使用します。

### InsertRecord

新規タスクがノードに入ったときに書き込む pending 状態。イベント台帳には `task.input` イベントを追加します。

| フィールド | 型 | 説明 |
|------|------|------|
| `input_event_id` | `int` | タスク入力イベント ID（`TaskInputEvent.input_id`） |
| `ts` | `float` | レコードのタイムスタンプ |
| `node` | `str` | ノード名 |
| `task` | `Any` | タスクの JSON フレンドリーなペイロード（`to_persisted_payload` 適用済み） |
| `parent_ids` | `tuple[int, ...]` | 親イベント ID。デフォルト `()`；上流から配信された場合はそのタスクを生成した result イベント ID |

### PromoteSuccessRecord

pending 状態を success に昇格させてタスク結果を書き込み、同時にイベント台帳へ `task.success` イベントを追加します。

| フィールド | 型 | 説明 |
|------|------|------|
| `input_event_id` | `int` | タスク入力イベント ID（`TaskSuccessEvent.task_id`） |
| `success_id` | `int` | 成功イベント ID（`TaskSuccessEvent.success_id`） |
| `ts` | `float` | レコードのタイムスタンプ |
| `node` | `str` | ノード名 |
| `result` | `Any` | タスク結果の JSON フレンドリーなペイロード |

### PromoteFailedRecord

pending 状態を failed に昇格させ、`task.error` イベントを追加します。

| フィールド | 型 | 説明 |
|------|------|------|
| `input_event_id` | `int` | タスク入力イベント ID（`TaskFailEvent.task_id`） |
| `error_id` | `int` | 最終失敗イベント ID（`TaskFailEvent.error_id`） |
| `ts` | `float` | レコードのタイムスタンプ |
| `node` | `str` | ノード名 |
| `error_type` | `str` | 例外型名（`type(exception).__name__`） |
| `error_message` | `str` | 例外メッセージ（`str(exception)`） |

### UpdateRetryRecord

pending 状態のリトライ回数と直近の失敗情報を更新し、`task.retry` イベントを追加します。

| フィールド | 型 | 説明 |
|------|------|------|
| `input_event_id` | `int` | タスク入力イベント ID（`TaskRetryEvent.task_id`） |
| `retry_id` | `int` | リトライイベント ID（`TaskRetryEvent.retry_id`） |
| `ts` | `float` | レコードのタイムスタンプ |
| `node` | `str` | ノード名 |
| `retry_times` | `int` | リトライ済み回数（`TaskRetryEvent.retry_times`） |
| `error_type` | `str` | 直近の例外型名 |
| `error_message` | `str` | 直近の例外メッセージ |

### PromoteSkippedRecord

pending 状態を skipped に昇格させ、`task.skip` イベントを追加します。

| フィールド | 型 | 説明 |
|------|------|------|
| `input_event_id` | `int` | タスク入力イベント ID（`TaskSkipEvent.task_id`） |
| `skip_id` | `int` | スキップイベント ID（`TaskSkipEvent.skip_id`） |
| `ts` | `float` | レコードのタイムスタンプ |
| `node` | `str` | ノード名 |

### InsertTerminationInputRecord

`termination.input` イベントを 1 件書き込むだけで、状態スナップショットは生成しません。

| フィールド | 型 | 説明 |
|------|------|------|
| `termination_id` | `int` | 終了シグナルイベント ID（`TerminationInputEvent.termination_id`） |
| `ts` | `float` | レコードのタイムスタンプ |
| `node` | `str` | ノード名 |

### InsertTerminationMergeRecord

`termination.merge` イベントとそのすべての親辺を書き込みます。

| フィールド | 型 | 説明 |
|------|------|------|
| `termination_id` | `int` | マージ後の終了シグナルイベント ID（`TerminationMergeEvent.termination_id`） |
| `ts` | `float` | レコードのタイムスタンプ |
| `node` | `str` | ノード名 |
| `parent_ids` | `tuple[int, ...]` | マージに参加した終了シグナルイベント ID |

### LifecycleRecord

```python
type LifecycleRecord = (
    InsertRecord
    | PromoteSuccessRecord
    | PromoteFailedRecord
    | UpdateRetryRecord
    | PromoteSkippedRecord
    | InsertTerminationInputRecord
    | InsertTerminationMergeRecord
)
```

`LifecycleInlet.send()` と `LifecycleSpout._handle_record()` はいずれもこの共用型を受け取り、`match` で具体型に応じて書き込みセマンティクスを決定します。

## LifecycleSpout

`LifecycleSpout` は `BaseSpout` を継承し、SQLite データベースファイルの作成と書き込みを管理します。

### 初期化と起動

```python
class LifecycleSpout(BaseSpout):
    def __init__(self) -> None:
        """ライフサイクルレコードリスナーを初期化します。"""
        super().__init__()

        self.db_path: Path | None = None
        self._conn: sqlite3.Connection | None = None
```

起動後（`_before_start()`）、`./lifecycles/{date}/` ディレクトリ下に `flow_lifecycle({time}).sqlite3` ファイルを作成し、sqlite 接続を確立します。時刻部分は `%H-%M-%S-%f` から取得しミリ秒に切り詰めるため、同一秒内に複数回実行しても互いに上書きされません。

```python
from celestialflow.persist import LifecycleSpout

lifecycle_spout = LifecycleSpout()
lifecycle_spout.start()
print(lifecycle_spout.db_path)  # ./lifecycles/2026-11-13/flow_lifecycle(....).sqlite3
lifecycle_spout.stop()
```

`_after_stop()` はまず `commit()` を実行してから接続を閉じ、残存するトランザクションの永続化を確実にします。

### _handle_record のレコード型

`LifecycleSpout._handle_record(record: LifecycleRecord)` は各レコードについてまずイベント台帳を書き込み、必要に応じて状態スナップショットを進めます:

| レコード | イベント台帳 | 状態スナップショット |
|------|---------|---------|
| `InsertRecord` | `insert_event` で `task.input` を書き込み；`insert_event_parents` で `parent_ids` の親辺を書き込み | `insert_record` で `pending` を書き込み、`current_event_id = input_event_id` |
| `PromoteSuccessRecord` | `insert_event` で `task.success` を書き込み；親辺は `input_event_id` を指す | `promote_record_to_success_by_input_event_id`：`status='success'`、結果を書き込み、`current_event_id = success_id`、エラーフィールドをクリア |
| `PromoteFailedRecord` | `insert_event` で `task.error` を書き込み；親辺は `input_event_id` を指す | `promote_record_to_failed_by_input_event_id`：`status='failed'`、エラー情報を書き込み、`current_event_id = error_id` |
| `UpdateRetryRecord` | `insert_event` で `task.retry` を書き込み；親辺は `input_event_id` を指す | `update_retry_by_input_event_id`：`pending` を維持し、`retry_times` と直近のエラーを更新、`current_event_id = retry_id` |
| `PromoteSkippedRecord` | `insert_event` で `task.skip` を書き込み；親辺は `input_event_id` を指す | `promote_record_to_skipped_by_input_event_id`：`status='skipped'`、`current_event_id = skip_id`、エラーフィールドをクリア |
| `InsertTerminationInputRecord` | `insert_event` で `termination.input` を書き込み | なし |
| `InsertTerminationMergeRecord` | `insert_event` で `termination.merge` を書き込み；`insert_event_parents` で全 `parent_ids` の親辺を書き込み | なし |

書き込みセマンティクス：

- 接続が未初期化（`_conn is None`）の場合は `InitializationError` を送出；
- イベント型文字列は `runtime.util_types.CTreeEvent`（`task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge`）由来；
- `insert_event_parents` は**既に存在する**親イベントに対してのみ辺を書き込み、欠落した親イベントはスキップされます；したがって親イベントは子イベントより先に書き込まれている必要があります（同一タスクの処理順序は自然にこれを満たします）；
- 各下位書き込み関数は「実際にレコードを変更したか」の `bool` を返し、`changed` は論理和で累積されます；`changed` が `True` の場合にのみ `commit()` します。

### 状態キーとイベントポインタ

`status` テーブルは 2 つのイベント ID を同時に保存します:

- `input_event_id`：タスクの安定した識別子で、`TaskInputEvent.input_id` に等しい；すべての昇格 / リトライ更新はこれを `WHERE` 条件とし、一意インデックスが作成されています；
- `current_event_id`：現在の状態に対応する最新イベント ID で、success / failed / skipped / retry に伴って進み、同様に一意インデックスが作成されています。

したがって同一タスクの状態を更新する際に `input_event_id` が書き換えられることはなく、イベントの進展は `events` / `event_parents` に完全に保持され、`load_event_record` / `load_event_parent_ids` で追跡できます。

### ファイルパス

Lifecycle データはデフォルトで `./lifecycles/` ディレクトリ下に保存され、日付ごとにアーカイブされます：

```text
./lifecycles/
└── 2026-11-13/
    └── flow_lifecycle(14-30-05-123).sqlite3
```

## LifecycleInlet

```python
class LifecycleInlet(BaseInlet):
    def send(self, record: LifecycleRecord) -> None: ...
```

- `BaseInlet` のみを継承し、**もはや `Observer` ではありません**。イベントを消費しません；
- `send()` は `BaseInlet.send()` に転送し、レコードをバインド済み spout のキューへ入れます；
- spout が未バインドの状態で `send()` を呼ぶと、`BaseInlet` が `InitializationError` を送出します；
- `bind_spout(spout)` は `BaseInlet` 由来で、チェーン呼び出しを可能にするため `self` を返します。

```python
lifecycle_inlet = LifecycleInlet().bind_spout(lifecycle_spout)
```

## LifecycleObserver

```python
class LifecycleObserver(Observer):
    def __init__(self) -> None: ...

    @property
    def db_path(self) -> Path | None: ...
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_event(self, event: Event) -> None: ...
```

- `__init__` 内部で `LifecycleSpout` を作成し、`LifecycleInlet().bind_spout(spout)` を構築します；
- `db_path` は spout のデータベースパスをそのまま透過し、spout 未起動時は `None`；
- `start()` / `stop()` はそれぞれ spout のバックグラウンド書き込みループを起動 / 停止します；
- `on_event()` はイベント型に応じてレコードを生成し、関心のないイベントは `case _: pass` に落ちて無視されます。

### イベントからレコードへのマッピング

| イベント | 生成されるレコード | フィールドの由来 |
|------|-----------|---------|
| `TaskInputEvent` | `InsertRecord` | `input_event_id=event.input_id`、`node=event.node`、`task=to_persisted_payload(event.task)`、`parent_ids=event.parent_ids` |
| `TaskSuccessEvent` | `PromoteSuccessRecord` | `input_event_id=event.task_id`、`success_id=event.success_id`、`node=event.node`、`result=to_persisted_payload(event.result)` |
| `TaskFailEvent` | `PromoteFailedRecord` | `input_event_id=event.task_id`、`error_id=event.error_id`、`node=event.node`、`error_type=type(event.exception).__name__`、`error_message=str(event.exception)` |
| `TaskSkipEvent` | `PromoteSkippedRecord` | `input_event_id=event.task_id`、`skip_id=event.skip_id`、`node=event.node` |
| `TaskRetryEvent` | `UpdateRetryRecord` | `input_event_id=event.task_id`、`retry_id=event.retry_id`、`node=event.node`、`retry_times=event.retry_times`、直近のエラータイプ / メッセージ |
| `TerminationInputEvent` | `InsertTerminationInputRecord` | `termination_id=event.termination_id`、`node=event.node` |
| `TerminationMergeEvent` | `InsertTerminationMergeRecord` | `termination_id=event.termination_id`、`node=event.node`、`parent_ids=tuple(event.parent_ids)` |

説明:

- すべてのレコードの `ts` はレコード構築時刻の `datetime.now().timestamp()` を取得します；
- タスク系イベント（`TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskSkipEvent` / `TaskRetryEvent`）は同時にイベント台帳を書き込み状態スナップショットを維持します；終了シグナルイベントはイベント台帳のみを書き込み、状態行を生成しません；ノード / グラフイベントは無視されます；
- リトライレコードは `pending` 状態を保ち、最終的には成功 / 失敗 / スキップのレコードによって昇格されます；
- `LifecycleObserver` はキューへの書き込みのみを行い、データベースを直接操作しません；すべての I/O は `LifecycleSpout` のバックグラウンドスレッドで実行されます。

## 使用例

### 観測者ファサード経由（推奨）

```python
from celestialflow.observer import TaskInputEvent, TaskSuccessEvent
from celestialflow.persist import LifecycleObserver

observer = LifecycleObserver()
observer.start()
try:
    observer.on_event(
        TaskInputEvent(node="StageA", task="hello", task_repr="'hello'", input_id=1)
    )
    observer.on_event(
        TaskSuccessEvent(
            node="StageA",
            task="hello",
            task_repr="'hello'",
            result="HELLO",
            result_repr="'HELLO'",
            elapsed=0.01,
            task_id=1,
            success_id=2,
        )
    )
finally:
    observer.stop()

print(observer.db_path)  # ./lifecycles/2026-11-13/flow_lifecycle(...).sqlite3
```

実際の使用では、`LifecycleObserver` は `assembly/core_run.py` の `run_local_resources` / `run_reporting_resources` によって hub に登録され、hub の `start()` / `stop()` とともに統一的に起動・停止されます；コンテキスト自体は `None` を `yield` し、データベースパスは `observers.find(LifecycleObserver).db_path` で取得する必要があります。

### 手動でレコードを送出

```python
from celestialflow.persist import InsertRecord, LifecycleInlet, LifecycleSpout

spout = LifecycleSpout()
spout.start()
inlet = LifecycleInlet().bind_spout(spout)

inlet.send(InsertRecord(input_event_id=1, ts=0.0, node="StageA", task={"x": 1}))

spout.stop()
```

永続化済みレコードを読み取る場合は `util_sqlite` の読み取り関数を使用してください：`load_tasks_grouped_by_node`（指定状態のレコードを node ごとにグループ化して読み取る）、`load_task_error_records`（ある node の `(task, (error_type, error_message))` ペアを読み取る）、`load_task_result_records`（ある node の `(task, result)` ペアを読み取る）。イベントの血縁を追跡する場合は `load_event_record`（単一イベントを読み取る）と `load_event_parent_ids`（あるイベントの親イベント ID を読み取る）を使用します。

```python
from celestialflow.persist.util_sqlite import load_event_parent_ids, load_event_record

event = load_event_record("lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3", 2)
parents = load_event_parent_ids("lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3", 2)
print(event, parents)
```

## 注意事項

1. **SQLite ストレージ**：WAL モード + `check_same_thread=False` を使用し、スレッドを跨いだ読み書きをサポートします（`util_sqlite.connect_db` を参照）。
2. **状態スナップショット + イベント台帳**：`status` は `input_event_id` を安定した識別子とし、`current_event_id` が最新イベントを指します；`events` / `event_parents` はイベントと血縁を不変に記録し、両者は `_handle_record` 内で同時に書き込まれます。
3. **オンデマンド commit**：下位の書き込み操作が実際にレコードを変更した場合のみ `commit()` し、`_after_stop()` でもう一度フォールバックコミットを行います。
4. **Inlet はキューへの書き込みのみ**：`LifecycleInlet` はデータベースを直接操作せず、イベントも消費しません；すべての I/O は `LifecycleSpout` のバックグラウンドスレッドで実行されます。
5. **観測者と入口は分離済み**：イベント消費は `LifecycleObserver.on_event()` が一元的に担い、`LifecycleInlet` は `send(record)` のみを保持します。
6. **パッケージを跨ぐインポート**：`Event` / `Observer` / 各 `*Event` は統一的に `from ..observer import (...)` のパッケージレベルインポートで取得し、`core_*` のパッケージ間インポート規則に従います。
