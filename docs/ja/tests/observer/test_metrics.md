# tests/observer/test_metrics.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.observer.MetricsObserver` のイベント駆動型の指標集約ロジックを検証します。外部 / 上流入力のカウント、成功 / 失敗 / スキップのカウント、ノード実行状態の維持、ノード別に隔離されたグラフレベルの指標ビューを検証します。テストが構築する `TaskInputEvent` は `parent_ids` を明示的に保持し、外部注入と上流配信という 2 つのソースのイベント形態を明確にします。`MetricsObserver` はフレームワークが現在持つ唯一の指標オブザーバー実装であり、イベントに応じて更新され、外部に読み取り専用の指標スナップショットを提供します。

## コアテスト対象

| クラス / 関数 | ソース | 説明 |
|-----------|------|------|
| `MetricsObserver` | `celestialflow.observer` | 指標オブザーバー。`NodeStartEvent` / `NodeEndEvent` / `TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskSkipEvent` イベントを消費し指標を集約 |
| `get_node_metrics(name)` | MetricsObserver | 単一ノードの指標を返す。未登録ノードは `None` を返す |
| `get_graph_metrics()` | MetricsObserver | 登録済み全ノードの指標スナップショットマップを返す |
| `NodeStatus` | `celestialflow.runtime.util_types` | ノード状態の列挙（`NOT_STARTED` / `RUNNING` / `STOPPED`） |
| `_external_input` / `_upstream_input` | ユーティリティ関数 | 外部入力（`input_id=1`、`parent_ids=()`）と上流配信（`input_id=2`、`parent_ids=(1,)`、`from_node` 付き）の `TaskInputEvent` を構築 |

## テストカバレッジマトリックス

### `TestMetricsObserverStorage` — 保存と読み取り

| ケース | カバレッジ対象 |
|------|---------|
| `test_unknown_node_returns_none` | 未登録ノードの `get_node_metrics("ghost")` が `None` を返す |

### `TestMetricsObserverEvents` — イベント集約

| ケース | カバレッジ対象 |
|------|---------|
| `test_external_input_counted` | 外部入力（`from_node=None`、`parent_ids=()`）は受信側のカウントのみ増加：`external_input == 1`、`input_total == 1` |
| `test_upstream_input_updates_both_sides` | 上流配信（`from_node="src"`、`parent_ids=(1,)`）は同時に受信側の上流カウント `upstream_counts` とソース側の下流カウント `downstream_counts` に書き込む |
| `test_success_fail_skip_counts` | 成功 / 失敗 / スキップイベントがそれぞれ `succeeded` / `failed` / `skipped` に書き込まれ、`processed` はこの三者合計 |
| `test_node_status_transitions` | `on_event(NodeStartEvent("a", "serial", 1, 10.0))` の後、状態は `RUNNING`、`start_time == 10.0`（イベントの `start_time` を直接使用し、コールバック内で `time.time()` をサンプリングしない）、`end_time == 0.0`；`on_event(NodeEndEvent("a", "serial", 1, 0.5, 20.0))` の後、状態は `STOPPED` かつ `end_time == 20.0` |

### `TestMetricsObserverGraphView` — グラフレベルビュー

| ケース | カバレッジ対象 |
|------|---------|
| `test_cells_are_isolated_between_nodes` | ノード間のストレージセルは互いに影響しない：操作されたノードの `succeeded` のみ変化 |
| `test_graph_metrics_covers_all_registered_nodes` | `get_graph_metrics()` が登録済み全ノード（`{"a", "b"}`）をカバー |

## 主要データフロー

```mermaid
flowchart LR
    In[TaskInputEvent] --> M[MetricsObserver.on_event]
    Ok[TaskSuccessEvent] --> M
    Fail[TaskFailEvent] --> M
    Skip[TaskSkipEvent] --> M
    Start[NodeStartEvent] --> M
    End[NodeEndEvent] --> M
    M --> Cell[ノード別ストレージセルで集約]
    Cell --> G[get_node_metrics / get_graph_metrics]
```

> 指標はノード別に隔離して保存されます。`downstream_counts` / `upstream_counts` はノード間の実際のデータ配信方向と回数を記録します。

## 実行方法

```bash
# 全部実行
pytest tests/observer/test_metrics.py -v

# 保存 / 読み取りテストのみ実行
pytest tests/observer/test_metrics.py -k "Storage" -v

# イベント集約テストのみ実行
pytest tests/observer/test_metrics.py -k "Events" -v

# グラフレベルビューテストのみ実行
pytest tests/observer/test_metrics.py -k "GraphView" -v
```

## 注意事項

- `MetricsObserver` は純粋なイベント駆動で指標を更新します。テストはイベントオブジェクトを直接構築して `on_event(event)` を呼び出しライフサイクルをシミュレートするため、実際のタスクグラフを実行する必要はありません。
- ノードのタイムスタンプは完全にイベント駆動です。`NodeStartEvent` の分岐は `event.start_time` を取得して `NodeMetrics.start_time` に書き込み、`end_time` を `0.0` にリセットします；`NodeEndEvent` の分岐は `event.end_time` を取得して `NodeMetrics.end_time` に書き込みます。そのためケースは `10.0` / `20.0` のような固定値で直接アサートでき、クロックのジッターを許容する必要がありません。
- 上流配信は一方で受信側（`upstream_counts` / `upstream_input`）、もう一方でソース側（`downstream_counts`）に書き込み、両者は同一イベント内で完了します。
- `TaskInputEvent.parent_ids` はイベントの血縁フィールド（上流成功イベント ID のタプル）であり、外部から直接注入する場合は空タプルです。`MetricsObserver` の集約分岐はこのフィールドを読み取らず、`from_node` が空かどうかだけで外部 / 上流入力を区別します。テストは 2 つの形態を明示的に構築してイベント契約を固定します。
- 関連実装は `src/celestialflow/observer/core_metrics.py` にあります。
