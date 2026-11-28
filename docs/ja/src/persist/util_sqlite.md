# src/celestialflow/persist/util_sqlite.py

> 📅 最終更新日: 2026/11/26

`persist/util_sqlite.py` は SQLite データベースの接続管理、状態スナップショットの読み書き、イベント台帳の読み書きツールを提供し、`LifecycleSpout` の基盤となるストレージエンジンです。

関数は**接続のライフサイクルの帰属**によって 2 種類に分かれます：

- **呼び出し側の接続を再利用する書き込み操作**：`sqlite3.Connection` を明示的に受け取り、開く / `commit()` / 閉じるのは呼び出し側（`LifecycleSpout`）の責任です；
- **接続を自前で保持する読み取り操作**：内部で自ら `connect_db()` し、`finally` で `close()` します。

シリアライズツール（`normalize_record` / `row_to_record_dict` / `normalize_event_record` / `row_to_event_dict`）は接続に触れません。

## コア関数概要

| 関数 | シグネチャの要点 | 説明 |
|------|---------|------|
| `connect_db` | `(db_path) -> Connection` | 接続を作成し、PRAGMA を設定し、3 つのテーブルとインデックスの存在を確保 |
| `normalize_record` | `(record) -> dict \| None` | 状態レコードを sqlite へ書き込み可能な引数辞書に正規化；`input_event_id` がない場合は `None` を返す |
| `row_to_record_dict` | `(row) -> dict` | `sqlite3.Row` を対外的な状態辞書に復元 |
| `normalize_event_record` | `(record) -> dict \| None` | イベントレコードを正規化；`event_id` がない場合は `None` を返す |
| `row_to_event_dict` | `(row) -> dict` | `sqlite3.Row` を対外的なイベント辞書に復元 |
| `insert_record` | `(conn, record) -> bool` | 状態スナップショット（例: `pending`）を 1 件挿入 |
| `insert_event` | `(conn, event) -> bool` | イベント台帳レコードを 1 件挿入 |
| `insert_event_parents` | `(conn, event_id, parent_ids) -> int` | イベントの親辺を書き込み、実際に挿入した件数を返す |
| `promote_record_to_success_by_input_event_id` | `(conn, input_event_id, current_event_id, result, *, ts) -> bool` | `success` に昇格し、結果を書き込む |
| `promote_record_to_failed_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts, error_type="", error_message="") -> bool` | `failed` に昇格し、現在のイベントポインタを進める |
| `promote_record_to_skipped_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts) -> bool` | `skipped` に昇格し、現在のイベントポインタを進める |
| `update_retry_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts, retry_times, error_type="", error_message="") -> bool` | pending を保ち、リトライ回数、直近のエラー、現在のイベントポインタを更新 |
| `delete_record_by_input_event_id` | `(conn, input_event_id) -> bool` | `input_event_id` で状態を削除 |
| `load_event_record` | `(db_path, event_id) -> dict \| None` | 単一のイベントレコードを読み取る |
| `load_event_parent_ids` | `(db_path, event_id) -> list[int]` | あるイベントの全親イベント ID を読み取る（昇順） |
| `load_tasks_grouped_by_node` | `(db_path, statuses=("failed", "pending")) -> dict[str, list[dict]]` | 指定状態を node 別にグループ化して読み取る |
| `load_task_error_records` | `(db_path, node) -> list[tuple[task, (error_type, error_message)]]` | ある node の失敗タスクとエラーのペアを読み取る |
| `load_task_result_records` | `(db_path, node) -> list[tuple[task, result]]` | ある node の成功タスクと結果のペアを読み取る |

> プライベート補助関数 `_ensure_table(conn)` は `connect_db` からのみ呼び出され、外部には公開されません。

```mermaid
flowchart LR
    subgraph Write["書き込みパス（conn を再利用）"]
        W1[insert_record]
        W2[insert_event]
        W3[insert_event_parents]
        W4[promote_record_to_*_by_input_event_id]
        W5[update_retry_by_input_event_id]
        W6[delete_record_by_input_event_id]
    end
    subgraph Read["読み取りパス（conn を自己保持）"]
        R1[load_event_record]
        R2[load_event_parent_ids]
        R3[load_tasks_grouped_by_node]
        R4[load_task_error_records]
        R5[load_task_result_records]
    end
    Spout[LifecycleSpout] -->|conn を保持| Write
    W1 --> Status[(status テーブル)]
    W4 --> Status
    W5 --> Status
    W6 --> Status
    W2 --> Events[(events テーブル)]
    W3 --> Parents[(event_parents テーブル)]
    Read -->|connect_db + close| Status
    Read -->|connect_db + close| Events
    Read -->|connect_db + close| Parents
```

## データベーステーブル構造

データベースは 3 つのテーブルを含みます：1 つの**状態スナップショットテーブル**と 2 つの**イベント台帳テーブル**です。

### status（状態スナップショット）

```sql
CREATE TABLE IF NOT EXISTS status (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    input_event_id INTEGER NOT NULL,
    current_event_id INTEGER NOT NULL,
    ts REAL,
    node TEXT NOT NULL,
    status TEXT NOT NULL,
    error_type TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    task_json TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT 'null',
    retry_times INTEGER NOT NULL DEFAULT 0
)
```

- `input_event_id`：タスクの安定した識別子で、`TaskInputEvent.input_id` に等しく、すべての昇格 / リトライ更新がこれを位置指定条件とします；
- `current_event_id`：現在の状態に対応する最新イベント ID で、success / failed / skipped / retry に伴って進みます；
- `status`：`pending` / `success` / `failed` / `skipped`；
- `task_json` / `result_json`：JSON 文字列列；`error_type` / `error_message` / `retry_times` はエラーとリトライ情報を保存します。

### events（不変イベント台帳）

```sql
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY,
    event_type TEXT NOT NULL,
    node TEXT NOT NULL,
    ts REAL NOT NULL
)
```

`event_type` は `runtime.util_types.CTreeEvent` の定数：`task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge` を取ります。

### event_parents（イベント血縁）

```sql
CREATE TABLE IF NOT EXISTS event_parents (
    event_id INTEGER NOT NULL,
    parent_id INTEGER NOT NULL,
    PRIMARY KEY (event_id, parent_id),
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (parent_id) REFERENCES events(event_id) ON DELETE CASCADE
)
```

**インデックス：**

- `idx_status_input_event_id`（UNIQUE）：`input_event_id` で高速に特定し、1 つの入力イベントには 1 件の状態しか存在しないことを保証
- `idx_status_current_event_id`（UNIQUE）：`current_event_id` で高速に特定し、各イベントが最大 1 件の状態に対応することを保証
- `idx_status_status_id`：`(status, id)` の組み合わせ検索
- `idx_events_type_ts`：`(event_type, ts)` でイベントを検索
- `idx_events_node_ts`：`(node, ts)` でイベントを検索
- `idx_event_parents_parent_id`：`parent_id` で子イベントを逆引き

> 旧ライブラリの移行は提供しません：旧テーブル `records` のみが存在する、または新しい列を欠くデータベースは自動アップグレードされず、旧ライブラリを削除して再構築する必要があります。

> テーブル内の `node` フィールドはタスクが属するノードを識別します（ビジネスフィールドであり、呼び出し側が明示的に書き込む必要があります）。

## 接続管理

### connect_db

```python
def connect_db(db_path: str | Path) -> sqlite3.Connection:
```

- まず `mkdir(parents=True, exist_ok=True)` で親ディレクトリを作成；
- PRAGMA を自動設定：
  - `journal_mode=WAL` — 書き込み操作が読み取りをブロックしない
  - `synchronous=NORMAL` — パフォーマンスと安全性のバランス
  - `foreign_keys=ON` — 外部キー制約を有効化（`event_parents` のカスケード削除がこれに依存）
- `check_same_thread=False` — スレッドを跨いだ使用を許可（使用側の spout は単一の消費スレッドのみ）；
- `row_factory = sqlite3.Row` のため、クエリ結果は列名で値を取得できます；
- 最後に `_ensure_table(conn)` を呼び出してテーブル作成、列の補完、インデックス作成を行い、`commit()` します。

> 本関数は**接続の作成のみ**を担当し、閉じる / コミットするのは呼び出し側の責任です。

## レコードのシリアライズ

### normalize_record

```python
def normalize_record(record: dict[str, Any]) -> dict[str, Any] | None:
```

- `input_event_id` は `record["input_event_id"]` をそのまま取得；欠落している場合は `None` を返します（ビジネスレコードではないものは無視され、旧フィールド `event_id` は受け付けません）。
- `current_event_id` が欠落している場合は `input_event_id` と同じ値をデフォルトとします。
- ビジネスレコードは `node`、`status`、`task_json` を明示的に提供する必要があります。
- 出力は標準パラメータ辞書：`input_event_id` / `current_event_id` / `node` / `status` / `error_type` / `error_message` / `ts` / `task_json` / `result_json` / `retry_times`。`task_json` / `result_json` は `json.dumps(..., ensure_ascii=False)` の結果です。
- 省略時の値：`error_type` / `error_message` は空文字列、`ts` は `0.0`、`retry_times` は `0`。

### row_to_record_dict

```python
def row_to_record_dict(row: sqlite3.Row) -> dict[str, Any]:
```

sqlite の状態行を対外的なレコード辞書（`id` / `input_event_id` / `current_event_id` / `ts` / `node` / `status` / `error_type` / `error_message` / `task_json` / `result_json` / `retry_times`）に変換します。`task_json` / `result_json` は `json.loads` で復元されます。

### normalize_event_record

```python
def normalize_event_record(record: dict[str, Any]) -> dict[str, Any] | None:
```

- `event_id` が欠落している場合は `None` を返します（ビジネスレコードではないものは無視されます）。
- ビジネスイベントは `event_type` と `node` を明示的に提供する必要があります。
- 出力は `event_id` / `event_type` / `node` / `ts`（`ts` の省略時は `0.0`）。

### row_to_event_dict

```python
def row_to_event_dict(row: sqlite3.Row) -> dict[str, Any]:
```

sqlite のイベント行を対外的な辞書（`event_id` / `event_type` / `node` / `ts`）に変換します。

## 書き込み操作（呼び出し側の接続を再利用）

以下の関数は `conn` を受け取り、**コミットもクローズも行いません**。変更後は呼び出し側が自ら `commit()` します。`insert_event_parents` が挿入件数を返すのを除き、戻り値はいずれも `bool` で、実際にレコードへ影響したかどうかを表します（`cursor.rowcount > 0`。`insert_*` は INSERT の実行に成功した後 `True`、ビジネスレコードが無視された場合は `False` を返します）。

| 関数 | 動作 |
|------|------|
| `insert_record(conn, record)` | 正規化後に `status` へ INSERT；`input_event_id` の一意インデックスに依存するため、重複書き込みは `sqlite3.IntegrityError` を送出 |
| `insert_event(conn, event)` | 正規化後に `events` へ INSERT；`event_id` が主キーのため、重複書き込みは `sqlite3.IntegrityError` を送出 |
| `insert_event_parents(conn, event_id, parent_ids)` | `event_id` に対して `(event_id, parent_id)` を 1 件ずつ書き込み；**親イベントが既に `events` に存在する場合のみ**書き込み、欠落した親イベントはスキップ；実際に挿入した件数を返す |
| `promote_record_to_success_by_input_event_id(conn, input_event_id, current_event_id, result, *, ts)` | `status='success'`、`ts` と `result_json` を書き込み、`current_event_id` を成功イベントへ進め、同時に `error_type` / `error_message` をクリア |
| `promote_record_to_failed_by_input_event_id(conn, input_event_id, current_event_id, *, ts, error_type="", error_message="")` | `status='failed'`、`ts`、エラー情報を書き込み、`current_event_id` をエラーイベントへ進める |
| `promote_record_to_skipped_by_input_event_id(conn, input_event_id, current_event_id, *, ts)` | `status='skipped'`、`ts` を書き込み、`current_event_id` を進め、エラーフィールドをクリア |
| `update_retry_by_input_event_id(conn, input_event_id, current_event_id, *, ts, retry_times, error_type="", error_message="")` | `current_event_id` / `retry_times` / `ts` / エラー情報のみを更新し、`status` は**変更しない**（pending を維持） |
| `delete_record_by_input_event_id(conn, input_event_id)` | `DELETE FROM status WHERE input_event_id = ?` |

> すべての状態更新は **`input_event_id`** を位置指定条件とします；`current_event_id` は書き込まれる現在のイベントポインタにすぎず、タスクの識別子を変更しません。`input_event_id` と `current_event_id` にはいずれも一意インデックスがあるため、同一タスクの状態を重複初期化したり、2 つの状態が同一イベントを指したりすると `sqlite3.IntegrityError` をトリガーします。

## 読み取り操作（接続を自己保持）

以下の関数は内部で `connect_db(db_path)` を呼び出し、`finally` で `close()` するため、呼び出し側は接続を管理する必要がありません。

### load_event_record

```python
def load_event_record(db_path: str | Path, event_id: int) -> dict[str, Any] | None:
```

`event_id` で `events` テーブルを読み取ります；存在しない場合は `None` を返します。

### load_event_parent_ids

```python
def load_event_parent_ids(db_path: str | Path, event_id: int) -> list[int]:
```

`event_id` で `event_parents` 内のすべての `parent_id` を読み取り、昇順で返します。

### load_tasks_grouped_by_node

```python
def load_tasks_grouped_by_node(
    db_path: str | Path,
    statuses: Iterable[str] = ("failed", "pending"),
) -> dict[str, list[dict[str, Any]]]:
```

- `statuses` が空の場合は直接 `{}` を返します；
- `ORDER BY node ASC, id ASC` で読み取ります；
- `{node_name: [{"task_json": task, "error_type": str, "status": str}, ...]}` を返します。`task_json` はすでに `json.loads` で Python オブジェクトに復元されています。

### load_task_error_records

```python
def load_task_error_records(
    db_path: str | Path, node: str
) -> list[tuple[Any, tuple[str, str]]]:
```

指定した node の `status='failed'` のレコードを読み取り、`id ASC` 順に `[(task, (error_type, error_message)), ...]` を返します。

### load_task_result_records

```python
def load_task_result_records(db_path: str | Path, node: str) -> list[tuple[Any, Any]]:
```

指定した node の `status='success'` のレコードを読み取り、`id ASC` 順に `[(task, result), ...]` を返します。

## 使用例

### 基本的な書き込みと読み取り

```python
from celestialflow.persist.util_sqlite import (
    connect_db,
    insert_event,
    insert_event_parents,
    insert_record,
    load_task_result_records,
    promote_record_to_success_by_input_event_id,
)

# 1. 接続を作成（自動設定 + テーブル作成）
conn = connect_db("test_data.sqlite3")

# 2. 入力イベントと pending 状態を書き込み
insert_event(
    conn,
    {"event_id": 1, "event_type": "task.input", "node": "StageA", "ts": 0.0},
)
insert_record(
    conn,
    {
        "input_event_id": 1,
        "current_event_id": 1,
        "ts": 0.0,
        "node": "StageA",
        "status": "pending",
        "task_json": {"x": 1},
    },
)

# 3. 成功イベントを書き込み（親辺は入力イベントを指す）、状態を success に昇格
insert_event(
    conn,
    {"event_id": 2, "event_type": "task.success", "node": "StageA", "ts": 0.1},
)
insert_event_parents(conn, 2, [1])
promote_record_to_success_by_input_event_id(conn, 1, 2, {"y": 2}, ts=0.1)
conn.commit()
conn.close()

# 4. 読み取り時は関数が接続を自己管理
for task, result in load_task_result_records("test_data.sqlite3", node="StageA"):
    print(task, "->", result)
```

### イベント血縁の追跡

```python
from celestialflow.persist.util_sqlite import load_event_parent_ids, load_event_record

db_path = "lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3"
event = load_event_record(db_path, 2)
parents = load_event_parent_ids(db_path, 2)
print(event)  # {'event_id': 2, 'event_type': 'task.success', 'node': 'StageA', 'ts': ...}
print(parents)  # [1]
```

### node 別にグループ化して読み込む

```python
from celestialflow.persist.util_sqlite import load_tasks_grouped_by_node

grouped = load_tasks_grouped_by_node(
    "lifecycles/2026-10-30/flow_lifecycle(10-00-00-123).sqlite3",
    ("failed", "pending"),
)
for node_name, items in grouped.items():
    print(node_name, len(items))
```

### タスクのエラー / 結果ペアを読み取る

```python
from celestialflow.persist.util_sqlite import (
    load_task_error_records,
    load_task_result_records,
)

db_path = "lifecycles/2026-10-30/flow_lifecycle(10-00-00-123).sqlite3"
errors = load_task_error_records(
    db_path, node="StageA"
)  # [(task, (error_type, error_message))]
results = load_task_result_records(db_path, node="StageA")  # [(task, result)]
```

## 注意事項

1. **接続の帰属**：書き込み操作（`insert_*` / `promote_*` / `update_retry` / `delete`）は呼び出し側が `conn` を渡し、手動で `commit()` する必要があります；すべての `load_*` 読み取り関数は内部で自ら接続を確立して閉じます。
2. **状態識別子の安定性**：`status` は `input_event_id` でタスクを識別し、昇格 / リトライは `current_event_id` のみを更新して `input_event_id` は書き換えません。
3. **一意性**：`input_event_id` と `current_event_id` にはいずれも一意インデックスがあります；`insert_record` / `insert_event` は通常の `INSERT` を使用するため、重複書き込みは `sqlite3.IntegrityError` を送出し、呼び出し側が自ら処理する必要があります。
4. **イベント血縁**：`insert_event_parents` は既に存在する親イベントのみを接続します；親イベントを先に書き、子イベントを後に書く必要があり、そうでなければその親辺は静かにスキップされます。`event_parents` は `events` に対してカスケード外部キーを持ちます。
5. **フィルタリング規則**：`normalize_record` は `input_event_id` を欠く（旧 `event_id` も持たない）レコードを除外し（`None` を返す）、`insert_record` はそのまま `False` を返します；`normalize_event_record` も `event_id` を欠くレコードに対して同様です。
6. **JSON フィールド**：`task_json` と `result_json` はデータベース内では `json.dumps` 後の文字列です；`row_to_record_dict` と各 `load_*` 関数は読み取り時に `json.loads` で復元します。
7. **`retry_times`**：`update_retry_by_input_event_id` によって維持され、タスクが昇格する前のリトライ回数を記録します。
8. **ビジネスフィールドの明示的な書き込み**：`node` と `status` はビジネスフィールドであり、呼び出し側（`LifecycleObserver` が構築するレコードなど）が状態書き込み時に明示的に提供する必要があります。`normalize_record` はデフォルトの推定を行いません。
