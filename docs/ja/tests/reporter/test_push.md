# tests/reporter/test_push.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.reporter.core_push` のプッシュ経路を検証します：

- `PushObserver.on_event(event)` は `GraphStartEvent` / `TaskFailEvent` をそれぞれ `GraphStartRecord` / `TaskFailRecord` へマッピングし、`GraphEndEvent` を「終態スナップショット + セッションオフライン」の 2 レコードへ展開して順にエンキューする；
- `PushSpout._handle_record(record)` はレコード種別に応じて異なるエンドポイントへ POST し、2xx 以外では `ReporterError` を送出する；
- バックグラウンドスレッドがキューを消費し、単一レコードの失敗でスレッドは死なず、`stop()` 時に HTTP セッションをクローズする；
- `NullPushSpout` は HTTP セッションを確立せず、レコードを直接破棄する。

## コアテスト対象

| オブジェクト | 出所 | 説明 |
|------|------|------|
| `PushObserver` | `celestialflow.reporter` | オブザーバーファサード：構築引数 `(session_id, base_url, metrics_view, timeout=3.0)`；`start()` / `stop()` が spout を管理する；ほかに拍から呼ばれる `push_snapshot()` を持つ |
| `PushInlet` | 同上 | レコード入口。`send(record)` がバインドされた spout のキューへ書き込む |
| `PushSpout` | 同上 | プッシュ spout。レコード種別に応じてエンドポイントを振り分ける；`requests.Session` を自身で保持する |
| `NullPushSpout` | 同上 | 空実装の spout。消費したレコードを直接破棄する |
| `GraphStartRecord` / `GraphEndRecord` / `TaskFailRecord` / `SnapshotRecord` | `celestialflow.reporter` | 4 つの frozen dataclass で、`PushRecord` として共用される |
| `GraphStartEvent` / `GraphEndEvent` / `TaskFailEvent` | `celestialflow.observer` | エンキューマッピングの対象となる 3 種類のイベント |
| `NodeMetrics` | `celestialflow.runtime.util_types` | グラフ終了時にスナップショットを補完プッシュする際の指標型 |
| `ReporterError` | `celestialflow.runtime.util_errors` | 2xx 以外のレスポンスに対する想定例外 |
| `wait_until` | `tests/conftest.py` | バックグラウンドスレッドの消費完了をポーリング待機する（デフォルト 5 秒タイムアウト） |

## 主要なフェイクオブジェクトと補助関数

| 名前 | 用途 |
|------|------|
| `FakePostResponse` | レスポンスを模擬：`ok` と `status_code` を設定可能 |
| `FakePushSession` | `requests.Session` の代替：`post()` が `(url, json, timeout)` を記録し、`close()` が `closed = True` にする |
| `FakeMetricsView` | `MetricsView` の代替：`get_node_metrics()` はテーブル参照、`get_graph_metrics()` はグラフ全体の辞書を返す |
| `_fail_event(...)` | `TaskFailEvent(node, task, f"({task})", exception, task_id=1, error_id)` を構築。デフォルトは `error_id=21`、`node="s1"`、`task="data1"`、`ValueError("oops")` |
| `_start_event()` | グラフメタ情報付きの `GraphStartEvent` を構築（`g1` / `thread` / `is_dag=True` / 2 ノードと `node_meta`） |
| `_dequeue(observer)` | `observer._spout.get_queue()` からレコードを 1 件同期的に取り出し、スレッドを起動しない |

## テストカバレッジマトリクス

| ケース | カバレッジ目標 |
|------|---------|
| `test_observer_maps_task_fail_event` | 失敗イベント → `TaskFailRecord`、`event_id` / `node` / `task_json` / `error_type` / `error_message` / `ts` |
| `test_observer_maps_graph_start_event` | グラフ開始イベント → `GraphStartRecord`、グラフメタフィールドが完全に透過する |
| `test_observer_maps_graph_end_event_to_snapshot_then_shutdown` | グラフ終了イベント → 先に `SnapshotRecord`、後に `GraphEndRecord` |
| `test_spout_pushes_task_fail_to_push_error_endpoint` | `POST /api/push_error` とペイロードのフィールド |
| `test_spout_pushes_graph_start_to_graph_meta_endpoint` | `POST /api/push_graph_meta` とトップレベルのグラフメタフィールド |
| `test_spout_pushes_graph_end_to_shutdown_endpoint` | `POST /api/shutdown_session`、ペイロードは `session_id` のみ |
| `test_handle_record_raises_reporter_error_on_failure` | 2xx 以外のとき `_handle_record` が `ReporterError` を送出する |
| `test_observer_thread_drains_records_and_closes_session` | バックグラウンドスレッドが 2 件のレコードを消費し、キューが空になり、`stop()` 後にセッションがクローズされる |
| `test_observer_thread_survives_push_failure` | 継続的な失敗でもスレッドは死なず、レコードは消費され、スレッドは正常に停止できる |
| `test_null_spout_discards_records` | `NullPushSpout` は session を生成せず、レコードは排出される |

## 主要な挙動の詳細

### イベント → レコードマッピング

| イベント | 生成されるレコード | 使用フィールド |
|------|-----------|---------|
| `GraphStartEvent` | `GraphStartRecord` | `graph`、`graph_mode`、`start_time`、`is_dag`、`nodes`、`edges`、`source_nodes`、`node_meta` |
| `GraphEndEvent` | `SnapshotRecord` + `GraphEndRecord` | スナップショットは `to_status_snapshot(metrics_view.get_graph_metrics())` で生成；オフライン記録にフィールドはない |
| `TaskFailEvent` | `TaskFailRecord` | `event_id ← error_id`、`node`、`task_json ← to_persisted_payload(task)`、`error_type ← exception の型名`、`error_message ← str(exception)`、`ts ← time.time()` |
| その他のイベント | エンキューしない | `match` の `case _: pass` |

- グラフ終了イベントは 2 件のレコードを連続でエンキューするため、スナップショットは必ずオフライン通知より先に送信されます。
- `task_json` は `to_persisted_payload` を通るため、シリアライズできないオブジェクトは永続化可能な形へ投影されます。
- `error_id` はレコード内でのフィールド名が `event_id` です。

### レコード → エンドポイント

| レコード | エンドポイント | ペイロードの要点 |
|------|------|---------|
| `GraphStartRecord` | `{base_url}/api/push_graph_meta` | `session_id` + すべてのグラフメタフィールド（トップレベルに展開） |
| `GraphEndRecord` | `{base_url}/api/shutdown_session` | `{"session_id": ...}` のみで、終了時刻 / 所要時間は送信しない |
| `TaskFailRecord` | `{base_url}/api/push_error` | `session_id`、`event_id`、`node`、`task_json`、`error_type`、`error_message`、`ts` |
| `SnapshotRecord` | `{base_url}/api/push_snapshot` | `session_id`、`snapshot`、`timestamp = time.time()` |

- 各 POST は `timeout=self.timeout`（構築時のデフォルト `3.0`）を伴います；テストは `_timeout` として受け取るだけで、アサートを書き換えません。
- `graph_end` の意味論は「セッションのオフライン通知」です：サーバは受信後にセッションを終了としてマークしますが、セッションデータとエラーライブラリは引き続き保持されます。

### バックグラウンドスレッドと失敗の隔離

- `PushSpout.start()` は `BaseSpout._before_start()` で `requests.Session` を生成し、その後 daemon スレッドを起動して `get_queue()` をループします。
- `_handle_record` が送出する `ReporterError` は `BaseSpout` の消費ループに捕捉されて出力され、スレッドは消費を続けます；`get_pending_count()` は `finally` 内でデクリメントされます。
- `stop()` はキューへ終了シグナルを投入して `join`（最大 5 秒）し、スレッド終了後に `_after_stop()` が session をクローズします。
- スレッドのケースは `monkeypatch.setattr(push_module.requests, "Session", lambda: session)` でフェイクセッションを注入し、`wait_until` で消費完了を待ちます。
- `test_observer_thread_survives_push_failure` は `ok=False` のセッションを使用し、`get_pending_count() == 0` のみを待って最後に `session.closed` をアサートし、失敗が停止をブロックしないことを証明します。

### Null 版

`NullPushSpout` は `_handle_record` を直接破棄するよう上書きし、`_before_start` を上書きしないため、`requests.Session` を一切生成しません。テストは `requests.Session` を `pytest.fail(...)` に置き換え、呼ばれれば即座に失敗するようにします；その後起動し、2 件のレコードをエンキューしてキューが空になるのを待ち、停止します。

## 実行方法

```bash
# すべて実行
uv run pytest tests/reporter/test_push.py -v

# マッピングのみ
uv run pytest tests/reporter/test_push.py -k "maps" -v

# エンドポイントへのプッシュのみ
uv run pytest tests/reporter/test_push.py -k "endpoint" -v

# バックグラウンドスレッドのみ
uv run pytest tests/reporter/test_push.py -k "thread" -v

# Null 実装のみ
uv run pytest tests/reporter/test_push.py -k "null" -v
```

## 注意事項

- スレッドを使わないケースは `spout._session` に直接フェイクセッションを代入して `start()` を迂回します；これは被テスト実装のプライベートフィールド名 `_session` に依存するため、リネーム時にはテストも同期して変更する必要があります。
- スレッドのケースは `tests/conftest.py` の `wait_until`（ルート `conftest` 経由でインポート）に依存し、デフォルトのタイムアウトは 5 秒です；実際の所要時間はこれを大きく下回るはずです。
- キューにはエンキュー済みだが未消費のレコードが残る可能性があるため、テストは `observer._spout.get_queue().get()` で同期的に取り出し、スレッドを起動しません。
- グラフ終了時の終態スナップショットは渡された `metrics_view` に依存します；`FakeMetricsView` はデフォルトで空の辞書を返すため、`first.snapshot == {}` をアサートします。
- 関連実装は `src/celestialflow/reporter/core_push.py`、意味論の説明は `docs/zh-CN/src/reporter/core_push.md` を参照してください。
