# tests/persist/test_lifecycle.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.persist.core_lifecycle` の `LifecycleObserver` によるライフサイクル永続化能力を検証します。オブザーバーはタスクイベントと終了イベントを `LifecycleRecord` へ変換し、`LifecycleInlet.send()` 経由でバックグラウンドの `LifecycleSpout` へ投入し、spout が sqlite の 3 つのテーブル——状態スナップショットテーブル `status`、不変イベント台帳 `events`、イベント親辺テーブル `event_parents`——へ同期的に書き込みます。テストは同時に、エラー / 結果の読み戻し、リトライ回数、スキップと終了イベントの血縁もカバーします。

## コアテスト対象

| クラス / オブジェクト | 出所 | 説明 |
|-----------|------|------|
| `LifecycleObserver` | `celestialflow.persist.core_lifecycle` | オブザーバーファサード：内部で `LifecycleSpout` と `LifecycleInlet` を生成してバインドし、`start()` / `stop()` / `db_path` を提供する。`on_event(event)` 内でイベントをライフサイクルレコードへ変換する |
| `LifecycleRecord` | `celestialflow.persist.core_lifecycle` | レコードの共用型。メンバーは以下の 7 つの不変 dataclass |
| `InsertRecord` | 同上 | `TaskInputEvent` → `task.input` イベント + `pending` 状態を書き込む；`parent_ids` を保持して親辺の書き込みに使う |
| `PromoteSuccessRecord` | 同上 | `task.success` イベントを書き込み、pending を `success` へ昇格させ、`current_event_id` を `success_id` へ進める |
| `PromoteFailedRecord` | 同上 | `task.error` イベントを書き込み、pending を `failed` へ昇格させ、`current_event_id` を `error_id` へ進める |
| `UpdateRetryRecord` | 同上 | `task.retry` イベントを書き込み、pending の `retry_times` / 直近のエラー / `current_event_id` を更新する。状態は `pending` のまま |
| `PromoteSkippedRecord` | 同上 | `task.skip` イベントを書き込み、pending を `skipped` へ昇格させ、`current_event_id` を `skip_id` へ進める |
| `InsertTerminationInputRecord` | 同上 | `termination.input` イベントのみを書き込み、`status` には触れない |
| `InsertTerminationMergeRecord` | 同上 | `termination.merge` イベントと複数の親辺を書き込み、`status` には触れない |
| `LifecycleSpout` / `LifecycleInlet` | 同上 | バックグラウンド sqlite ライターとレコード入口；`LifecycleObserver` が内部で組み立てるため、テストは直接インスタンス化しない |
| `load_event_record` / `load_event_parent_ids` | `celestialflow.persist.util_sqlite` | イベント ID からイベント自体とその親イベント ID リストを読み取る |
| `load_task_error_records` / `load_task_result_records` | 同上 | ノード別に task-error / task-result ペアを読み取る |
| `connect_db` | 同上 | 接続を確立し、テーブル構造の初期化を担当する |
| イベント型 | `celestialflow.observer` | `TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskRetryEvent` / `TaskSkipEvent` / `TerminationInputEvent` / `TerminationMergeEvent` |

## sqlite テーブル構造

| テーブル | 意味論 | 主要カラム |
|----|------|--------|
| `status` | 現在の状態スナップショット（入力イベントごとに 1 行） | `input_event_id`（一意）、`current_event_id`（一意）、`ts`、`node`、`status`、`error_type`、`error_message`、`task_json`、`result_json`、`retry_times` |
| `events` | 不変イベント台帳 | `event_id` 主キー、`event_type`、`node`、`ts` |
| `event_parents` | イベントの因果辺 | `(event_id, parent_id)` 複合主キー、外部キーのカスケード削除 |

`status` は 2 つのイベントポインタで身元と進捗を区別します：`input_event_id` は「どの入力か」を識別し、`current_event_id` はその入力が現在どのイベントまで進化したかを指します（成功後は `success_id`、失敗後は `error_id`、スキップは `skip_id`、リトライは `retry_id`）。

## レコードマッピング

| イベント | 生成されるレコード | 永続化の意味論 |
|------|-----------|---------|
| `TaskInputEvent` | `InsertRecord(input_event_id=input_id, ts, node, task, parent_ids)` | `task.input` イベントを書き込む；`status` に `pending` 行を追加し、2 つのイベントポインタはいずれも `input_id` |
| `TaskSuccessEvent` | `PromoteSuccessRecord(input_event_id=task_id, success_id, ts, node, result)` | `task.success` イベントを書き込む（親辺は `task_id`）；`status="success"`、`current_event_id=success_id`、エラーフィールドをクリアし `result_json` を書き込む |
| `TaskFailEvent` | `PromoteFailedRecord(input_event_id=task_id, error_id, ts, node, error_type, error_message)` | `task.error` イベントを書き込む（親辺は `task_id`）；`status="failed"`、`current_event_id=error_id` |
| `TaskRetryEvent` | `UpdateRetryRecord(input_event_id=task_id, retry_id, ts, node, retry_times, error_type, error_message)` | `task.retry` イベントを書き込む（親辺は `task_id`）；`retry_times` / 直近のエラー / `current_event_id` のみを更新し、状態は `pending` のまま |
| `TaskSkipEvent` | `PromoteSkippedRecord(input_event_id=task_id, skip_id, ts, node)` | `task.skip` イベントを書き込む（親辺は `task_id`）；`status="skipped"`、`current_event_id=skip_id`、エラーフィールドをクリア |
| `TerminationInputEvent` | `InsertTerminationInputRecord(termination_id, ts, node)` | `termination.input` イベントのみを書き込む |
| `TerminationMergeEvent` | `InsertTerminationMergeRecord(termination_id, ts, node, parent_ids)` | `termination.merge` イベントとすべての親辺を書き込む |

## テストカバレッジマトリクス

| テストクラス | ケース数 | カバレッジ目標 |
|--------|--------|---------|
| `TestLifecyclePersistence` | 5 | 完全なライフサイクル（失敗 / 成功）とイベント血縁、成功結果の永続化、リトライの昇格、スキップの昇格、終了イベント |

## 主要テストシナリオ

### `test_lifecycle_persistence`

`入力 → 失敗` と `入力 → 成功` の 2 つの連鎖（s1 / s2）をカバーします。

- s1：`TaskInputEvent("s1", "data1", ..., input_id=1)` が `task.input` イベントと pending 状態を書き込み；続く `TaskFailEvent(..., error_id=21)` が failed へ昇格させます。
- s2：`TaskInputEvent("s2", ..., input_id=2)` + `TaskSuccessEvent(..., success_id=3)` が success へ昇格させます。
- `db_path` が存在し、拡張子が `.sqlite3` であることをアサートします；`load_task_error_records(db_path, "s1") == [("data1", ("ValueError", "oops"))]`。
- イベント台帳：イベント 1 は `task.input` / `s1` で親辺なし；イベント 21 は `task.error` / `s1` で親辺は `[1]`；イベント 3 は `task.success` / `s2` で親辺は `[2]`。
- 状態テーブルを `id` 昇順でアサートし、`(input_event_id, current_event_id)` が `[(1, 21), (2, 3)]` であること、さらに `node` / `status` / `error_type` / `error_message` / `task_json` / `result_json` をフィールドごとに照合します；2 件のレコードの `ts` はどちらも 0 より大きい。

### `test_success_persistence`

- s1、s2 にそれぞれ入力 + 成功イベント（結果 100 / 200）を送信し、`success_id` はそれぞれ 2 / 4。
- `load_task_result_records(db_path, "s1") == [("task1", 100)]` をアサートし、結果がノード別にペアで読み戻せることを証明します。

### `test_retry_persistence`

- s1：入力 1 → 2 回の `TaskRetryEvent`（`retry_id` 11、12、`retry_times` 1、2）→ 成功イベント 3。
- s2：入力 2 → 2 回のリトライ（`retry_id` 13、14）→ 失敗イベント 22。
- すべての状態イベントの親辺が所属する入力イベントを指すことをアサートします：11/12/3 の親辺は `[1]`、13/14/22 の親辺は `[2]`。
- 状態テーブルの `(input_event_id, current_event_id, retry_times)` は `[(1, 3, 2), (2, 22, 2)]`：成功後の `current_event_id` は `success_id`、失敗後は `error_id` で、リトライ回数は昇格時に保持されます。
- 成功行のエラーフィールドは空で `result_json` は `"ok"`；失敗行は最終エラー `("ValueError", "final boom")` を保持し `result_json` は `null`。

### `test_skip_persistence`

- s1：入力 1 + `TaskSkipEvent(..., skip_id=31)` で、状態は `skipped` へ昇格し `current_event_id=31`。
- s2：入力 2 + 成功イベント 3 を対照として実行。
- `(input_event_id, current_event_id, status)` が `[(1, 31, "skipped"), (2, 3, "success")]` であることをアサートします；スキップ行のエラーフィールドは空、`task_json` は `"skip_me"`、`result_json` は `null`。

### `test_termination_events_persist_to_event_tables`

- 2 つの `TerminationInputEvent`（`termination_id` 41、42）と 1 つの `TerminationMergeEvent(parent_ids=[41, 42], termination_id=50)` を送信します。
- イベント 41 の型が `termination.input` で親辺が空であること、イベント 50 の型が `termination.merge` で親辺が `[41, 42]` であることをアサートします。
- このケースは、終了イベントがイベント台帳にのみ入り、`status` 行を生成しないことを示します。

## データフロー

```mermaid
flowchart LR
    E[観測イベント] --> O[LifecycleObserver.on_event]
    O -->|InsertRecord| I[LifecycleInlet.send]
    O -->|PromoteSuccessRecord| I
    O -->|PromoteFailedRecord| I
    O -->|UpdateRetryRecord| I
    O -->|PromoteSkippedRecord| I
    O -->|InsertTermination*Record| I
    I -->|キュー| S[LifecycleSpout バックグラウンドスレッド]
    S --> T[(status 現在の状態)]
    S --> V[(events イベント台帳)]
    S --> P[(event_parents イベント血縁)]
    T --> A[load_task_error_records]
    T --> B[load_task_result_records]
    V --> C[load_event_record]
    P --> D[load_event_parent_ids]
```

## 実行方法

```bash
# すべて実行
pytest tests/persist/test_lifecycle.py -v

# キーワードでマッチ
pytest tests/persist/test_lifecycle.py -k "lifecycle" -v
pytest tests/persist/test_lifecycle.py -k "success" -v
pytest tests/persist/test_lifecycle.py -k "retry" -v
pytest tests/persist/test_lifecycle.py -k "skip" -v
pytest tests/persist/test_lifecycle.py -k "termination" -v
```

## 注意事項

- テストは `monkeypatch.chdir(tmp_path)` で作業ディレクトリを一時ディレクトリに切り替えるため、sqlite ファイルは一時ディレクトリ下の `lifecycles/<日付>/flow_lifecycle(<時刻>).sqlite3` に書き込まれ、テスト終了後に自動でクリーンアップされます。
- 各ケースはオブザーバーを明示的に `start()` / `stop()` します；`stop()` は残りのトランザクションをコミットし、sqlite 接続を閉じます。
- 失敗 / スキップ / 成功は `current_event_id` のみを進め、`input_event_id` は常にタスク入力イベント ID のままです。これにより同一タスクの複数回の進化が 1 つの状態行を共有でき、同時にイベント台帳が完全な血縁を保持します。
- リトライイベントは `task.retry` イベントを追加し `current_event_id` を `retry_id` へ進めますが、状態は `pending` のままで、後続の成功 / 失敗がさらにポインタを進めます。
- `LifecycleInlet` / `LifecycleSpout` は `LifecycleObserver` が内部で対にして生成するため、テストはキューを直接触らず、投入はすべて `LifecycleInlet.send(record)` 経由で行います。
- 関連実装は `src/celestialflow/persist/core_lifecycle.py` と `src/celestialflow/persist/util_sqlite.py` にあります。
