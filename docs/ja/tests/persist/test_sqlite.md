# tests/persist/test_sqlite.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.persist.util_sqlite` の sqlite ユーティリティ関数を検証し、テーブルとインデックスの作成、状態 / イベントの正規化、単一挿入、イベント親辺の書き込み、状態遷移（failed / success / skipped / retry）、`input_event_id` による削除、ノードまたはイベント ID による読み取りなどの機能が正確かつ信頼できることを確認します。

## コアテスト対象

被テスト関数はすべて `celestialflow.persist.util_sqlite` 由来です：

| 関数 | 説明 |
|------|------|
| `connect_db` | 接続を確立し（`check_same_thread=False`、WAL、`synchronous=NORMAL`、`foreign_keys=ON`）、`status` / `events` / `event_parents` テーブルとインデックスを作成する |
| `normalize_record` | 状態レコードの正規化；`input_event_id` を持たないメタ情報行は `None` を返す；`node` / `status` を欠く場合は `KeyError` を送出；`current_event_id` のデフォルトは `input_event_id` |
| `row_to_record_dict` | 状態行を対外的な辞書へ変換し、`task_json` / `result_json` をデシリアライズする |
| `normalize_event_record` | イベントレコードの正規化；`event_id` を持たない場合は `None` を返す；`event_type` / `node` を欠く場合は `KeyError` を送出 |
| `row_to_event_dict` | イベント行を対外的な辞書へ変換する |
| `insert_record` | 単一の状態を挿入する。メタ情報行は `False` を返す |
| `insert_event` | 単一のライフサイクルイベントを挿入する。メタ情報行は `False` を返す |
| `insert_event_parents` | イベントに親辺を書き込む；親イベントが存在しない場合はスキップし、実際に挿入した件数を返す |
| `promote_record_to_failed_by_input_event_id` | `input_event_id` で状態を failed に変更し、`current_event_id` を進めてエラー情報を書き込む |
| `promote_record_to_success_by_input_event_id` | `input_event_id` で状態を success に変更し、`current_event_id` を進めて結果を書き込む |
| `update_retry_by_input_event_id` | `input_event_id` で pending のリトライ回数 / 直近のエラー / 現在のイベントポインタを更新する。状態は変更しない；レコードが存在しない場合は `False` を返す |
| `delete_record_by_input_event_id` | `input_event_id` で状態を削除する |
| `load_event_record` | イベント ID からイベントを読み取る。存在しない場合は `None` を返す |
| `load_event_parent_ids` | イベント ID から親イベント ID リスト（昇順）を読み取る。存在しない場合は `[]` を返す |
| `load_task_error_records` | ノード別に `(task_json, (error_type, error_message))` リストを読み取る |
| `load_task_result_records` | ノード別に `(task_json, result_json)` リストを読み取る |

本ファイルにはさらに 2 つのテスト補助関数（被テスト対象ではない）が定義されています：

| 補助関数 | 説明 |
|----------|------|
| `_insert_records(sqlite_path, records)` | `connect_db` + `insert_record` で 1 件ずつ書き込み、`sqlite3.IntegrityError`（`input_event_id` の重複）が発生した場合はスキップし、実際に書き込んだ件数を返す |
| `_fetch_records(sqlite_path, status)` | `connect_db` で `status` 別にクエリし、`row_to_record_dict` で辞書リストに変換してアサーション用に読み取る |

## テーブル構造とインデックス

| テーブル | フィールド |
|----|------|
| `status` | `id`、`input_event_id`、`current_event_id`、`ts`、`node`、`status`、`error_type`、`error_message`、`task_json`、`result_json`、`retry_times` |
| `events` | `event_id`、`event_type`、`node`、`ts` |
| `event_parents` | `event_id`、`parent_id` |

インデックス：

| インデックス | 作用 |
|------|------|
| `idx_status_input_event_id` | `status.input_event_id` の一意インデックス |
| `idx_status_current_event_id` | `status.current_event_id` の一意インデックス |
| `idx_status_status_id` | 状態でフィルタし `id` で並べる |
| `idx_events_type_ts` | イベント型 + 時間でクエリする |
| `idx_events_node_ts` | ノード + 時間でクエリする |
| `idx_event_parents_parent_id` | あるイベントの子イベントを逆引きする |

## テストカバレッジマトリクス

| テストクラス | ケース数 | カバレッジ目標 |
|--------|--------|---------|
| `TestSpliteUtils` | 17 | テーブルとインデックスの作成、状態 / イベントの正規化、挿入と読み取り、イベント親辺（親イベント欠落を含む）、failed / success / retry の状態遷移、削除、ノード別ペア読み取り |

> テストクラス名 `TestSpliteUtils` は歴史的な綴り（本来は `TestSqliteUtils`）であり、ここではソースコードに合わせてそのまま残します。

## 主要テストシナリオ

### `test_connect_db_creates_table_and_indices`

- `connect_db` は `status` / `events` / `event_parents` の 3 テーブルを自動作成します。
- 6 つのインデックスがすべて存在することをアサートし、`PRAGMA index_list(status)` で `idx_status_input_event_id` が一意インデックスであることを確認します。
- `status` のフィールド順序が `id / input_event_id / current_event_id / ts / node / status / error_type / error_message / task_json / result_json / retry_times`、`events` のフィールド順序が `event_id / event_type / node / ts` であることを照合します。

### 正規化

- `normalize_record`：メタ情報行（`timestamp` / `graph_name` のみ）は `None` を返す；有効なレコードは `input_event_id` / `current_event_id`（デフォルトは入力イベント ID と等しい）、`retry_times=0` を補完し、`task_json` を JSON 文字列へシリアライズします。
- `normalize_record` は `node` または `status` を欠く場合に `KeyError` を送出し、メッセージに対応するフィールド名を含みます。
- `normalize_record` は旧フィールド `event_id` のみを持ち `input_event_id` を持たない場合に `None` を返し、旧フィールドの互換読み取りは行いません。
- `normalize_event_record`：`event_id` がない場合は `None`；有効なレコードはそのまま正規化される；`event_type` / `node` を欠く場合は `KeyError` を送出します。

### 挿入と読み取り

- `insert_record` はメタ情報行に `False`、有効なレコードに `True` を返します；`_fetch_records` で読み戻すと `task_json` はデシリアライズ済み、`result_json` は `None`、`id` は挿入順に自動増加します。
- `insert_event` はメタ情報行に `False`、有効なイベントに `True` を返します；`insert_event_parents(conn, 2, [1]) == 1`。
- イベント 2 は `row_to_event_dict` / `load_event_record` で読み戻したフィールドが一致し、`load_event_parent_ids(db_path, 2) == [1]`。
- 存在しないイベントの読み取り：`load_event_record(..., 999) is None`、`load_event_parent_ids(..., 999) == []`。
- `insert_event_parents` は親イベントが欠落している場合（イベント 2 のみが存在し、親辺が `[1, 3]`）に `0` を返し、外部キーエラーも発生させず、どの辺も書き込みません。

### 状態遷移

- `promote_record_to_failed_by_input_event_id`：waiting 状態（`input_event_id=9`）から `current_event_id=19` へ進め、`status="failed"`、`ts=9.5`、`error_type="RuntimeError"`、`error_message="boom"` を書き込み、`True` を返します。
- `promote_record_to_success_by_input_event_id`：pending（`input_event_id=8`）から `current_event_id=18` へ進め、`status="success"`、`ts=8.5` と `result_json` を書き込み、`task_json` は変化しません。
- `update_retry_by_input_event_id`：pending（`input_event_id=7`）に `retry_times=2`、`ts`、`error_type` / `error_message` と `current_event_id=17` を書き込み、状態は `pending` のまま、`True` を返します。
- 存在しない `input_event_id=999` への更新は `False` を返します。

### 削除

- `delete_record_by_input_event_id(conn, 2)` は `True` を返し、残ったレコードの `input_event_id` は `[1, 3]`。

### ペア読み取り

- `load_task_error_records(db_path, "s1")` は s1 の failed レコードのみを `id` 昇順で返し、要素は `(task_json, (error_type, error_message))`。
- `load_task_result_records(db_path, "s8")` は `[({"value": 8}, {"ok": True, "value": [1, 2, 3]})]` を返します。

## 実行方法

```bash
# 全部実行
pytest tests/persist/test_sqlite.py -v

# キーワードでマッチ
pytest tests/persist/test_sqlite.py -k "connect or normalize" -v
pytest tests/persist/test_sqlite.py -k "insert" -v
pytest tests/persist/test_sqlite.py -k "promote or retry" -v
pytest tests/persist/test_sqlite.py -k "delete" -v
pytest tests/persist/test_sqlite.py -k "load_task" -v
```

## 注意事項

- テストは `tmp_path` fixture を使用して一時 sqlite ファイルを作成し、テスト終了後に自動クリーンアップされます。
- `sample_errors` fixture は 3 件の有効なエラーレコード + 1 件のメタ情報行を提供します；有効なレコードは `input_event_id` フィールドを使用し、別途、旧フィールド `event_id` のみを持つレコードが受け付けられないことを検証するケースもあります。`sqlite_path` fixture は `tmp_path / "status.sqlite3"` パスを提供します。
- すべての書き込み操作は `connect_db` が返す接続上で実行され、テスト自身が `commit()` と `close()` を行います。
- `status.input_event_id` と `status.current_event_id` にはいずれも一意インデックスがあります；そのため `_insert_records` は重複 `input_event_id` による `IntegrityError` を捕捉してスキップします。
- ノード識別フィールドは統一的に `node` であり、ノード別に読み取り / フィルタするすべての関数は `node` を基準とします。
- 関連実装は `src/celestialflow/persist/util_sqlite.py` にあります。
