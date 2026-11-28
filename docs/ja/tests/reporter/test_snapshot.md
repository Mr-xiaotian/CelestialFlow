# tests/reporter/test_snapshot.py

> 📅 最終更新日: 2026/11/26

## 役割

レポートモジュールの状態スナップショット経路を検証します：

- `to_status_snapshot()` が `NodeMetrics` マッピングをプッシュペイロードへ投影する；
- `SnapshotTicker.on_tick()` がグラフ全体の指標を 1 回読み取り、`PushObserver.push_snapshot()` 経由で `SnapshotRecord` を 1 件エンキューする；
- `PushSpout` がスナップショットレコードを `/api/push_snapshot` へプッシュする。

> グラフ終了時の終態スナップショットの追加プッシュは `PushObserver.on_event(GraphEndEvent)` が担当し、関連ケースは `test_push.md` にあります。本ファイルではカバーしません。

## コアテスト対象

| オブジェクト | 出所 | 説明 |
|------|------|------|
| `to_status_snapshot(metrics)` | `celestialflow.reporter.util_snapshot` | ノード指標 → 状態辞書の純粋な投影関数 |
| `SnapshotTicker(metrics_view, sink)` | `celestialflow.reporter` | `Ticker` サブクラス；拍ごとにグラフ全体の指標を 1 回投影し `sink.push_snapshot()` を呼ぶ |
| `PushObserver` | `celestialflow.reporter` | `SnapshotSink` プロトコルを満たし、`push_snapshot()` がスナップショットを `SnapshotRecord` に包んでエンキューする |
| `PushSpout` / `SnapshotRecord` | `celestialflow.reporter` | スナップショットレコードとプッシュ spout |
| `NodeMetrics` / `NodeStatus` | `celestialflow.runtime.util_types` | 指標スナップショットとノード状態の列挙 |
| `TickEvent` | `celestialflow.ticker` | 直接構築し、クロックを起動しない |

## 主要なフェイクオブジェクトと補助関数

| 名前 | 用途 |
|------|------|
| `FakeMetricsView` | `get_node_metrics()` / `get_graph_metrics()` を実装した読み取り専用ビューの代替；`graph_calls` が `get_graph_metrics()` の呼び出し回数を記録する |
| `FakePushSession` | POST を記録する `requests.Session` の代替。`post()` は固定の成功レスポンスを返す |
| `make_metrics(node, *, succeeded=0)` | `NodeStatus.RUNNING` の `NodeMetrics` を構築：`start_time=1.0`、`end_time=0.0` で、`external_input` / `input_total` / `succeeded` / `processed` はすべて `succeeded`、失敗 / スキップ / 待機は `0`、上流 / 下流カウントは空の辞書 |
| `make_event(seq)` | 時刻フィールドを固定した `TickEvent` を構築する |

## テストカバレッジマトリクス

| ケース | カバレッジ目標 |
|------|---------|
| `test_to_status_snapshot_projects_node_metrics` | 投影出力のキー集合とフィールドマッピング |
| `test_handler_enqueues_snapshot_record` | `SnapshotTicker.on_tick` が `SnapshotRecord` を 1 件エンキューし、グラフ全体の指標を 1 回だけ読み取る |
| `test_spout_pushes_snapshot_to_push_snapshot_endpoint` | `POST /api/push_snapshot` の URL とペイロード（`session_id` / `snapshot` / `timestamp`） |

## 主要な挙動の詳細

### 投影フィールド

`to_status_snapshot` は各ノードについて以下のキーを出力します：

| 出力キー | 由来する `NodeMetrics` フィールド |
|--------|------------------------|
| `start_time` | `start_time` |
| `end_time` | `end_time` |
| `status` | `status`（`NodeStatus` 列挙。テストは `NodeStatus.RUNNING` を直接比較） |
| `tasks_input` | `input_total` |
| `tasks_succeeded` | `succeeded` |
| `tasks_failed` | `failed` |
| `tasks_skipped` | `skipped` |
| `tasks_processed` | `processed` |
| `tasks_pending` | `pending` |
| `upstream_counts` | `upstream_counts` |
| `downstream_counts` | `downstream_counts` |

テストはキー集合が `{"s1"}` であることをアサートし、`start_time` / `end_time` / `status` / `tasks_input` / `tasks_succeeded` / `upstream_counts` / `downstream_counts` を照合します；残りのフィールドは同一の辞書内包表記で保証されます。

### 拍の発火経路

```mermaid
flowchart LR
    Tick[SnapshotTicker.on_tick] --> View[FakeMetricsView.get_graph_metrics]
    View --> Proj[to_status_snapshot]
    Proj --> Sink[PushObserver.push_snapshot]
    Sink --> Q[(SnapshotRecord キュー)]
    Q --> Spout[PushSpout._handle_record]
    Spout --> API["POST /api/push_snapshot"]
```

- `SnapshotTicker.on_tick` → `to_status_snapshot(metrics_view.get_graph_metrics())` → `sink.push_snapshot(snapshot)`。
- テストは `observer._spout.get_queue()` から取り出したものが `SnapshotRecord` であり、`record.snapshot["s1"]["tasks_succeeded"] == 2`、かつ `view.graph_calls == 1` であることをアサートし、1 回の発火でグラフ全体の指標を 1 回だけ読み取ることを証明します。
- `SnapshotTicker` は投影とエンキューのみを行い、ネットワーク IO は行いません。

### プッシュペイロード

- エンドポイント：`{base_url}/api/push_snapshot`。
- ペイロード：`{"session_id": ..., "snapshot": {...}, "timestamp": time.time()}`。
- テストはまず `observer.push_snapshot({"s1": {"status": 1}})` を呼び出してエンキューし、続いて同期的にレコードを取り出して `PushSpout._handle_record` へ渡し、`payload["snapshot"] == {"s1": {"status": 1}}` かつ `payload["timestamp"] > 0` をアサートします。

## 実行方法

```bash
# すべて実行
uv run pytest tests/reporter/test_snapshot.py -v

# 投影関数のみ
uv run pytest tests/reporter/test_snapshot.py -k "status_snapshot" -v

# ハンドラのみ
uv run pytest tests/reporter/test_snapshot.py -k "handler" -v

# エンドポイントへのプッシュのみ
uv run pytest tests/reporter/test_snapshot.py -k "endpoint" -v
```

## 注意事項

- テストは `TickClock` を起動せず、`on_tick` を直接呼び出すため、タイミングの揺らぎはありません。
- `FakeMetricsView.graph_calls` は、1 回の発火でグラフ全体の指標を 1 回だけ読み取ることを確認するために使用します。これにより、ハンドラ内部でスナップショットが重複してペイロードが不整合になったり、余分なオーバーヘッドが発生したりするのを防ぎます。
- `SnapshotTicker` の第 2 引数は `SnapshotSink` プロトコルで、テストは `PushObserver` を渡します；エンキュー後はその内部 spout のキューから同期的に取り出します。
- `spout._session` に直接フェイクセッションを代入して `start()` を迂回します。`test_push.py` と同じ手法です。
- 関連実装は `src/celestialflow/reporter/core_snapshot.py` と `src/celestialflow/reporter/util_snapshot.py`、意味論の説明は `docs/zh-CN/src/reporter/core_snapshot.md` を参照してください。
