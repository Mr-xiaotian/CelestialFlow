# src/celestialflow/reporter/util_snapshot.py

> 📅 最終更新日: 2026/11/26

`util_snapshot.py` は**指標の射影**ツールを提供します。`MetricsView.get_graph_metrics()` が返す `NodeMetrics` マッピングを、プッシュチャネルで使用する状態辞書へ変換します。`SnapshotTicker`（周期スナップショット）と `PushObserver`（グラフ終了時の終態スナップショット）の両方から再利用されるため、ロジックの二重化を避ける目的で単独のファイルに切り出されています。

本モジュールは純粋なデータ変換のみを行い、ネットワーク IO も状態の保持も行いません。

## to_status_snapshot

```python
def to_status_snapshot(
    metrics: Mapping[str, NodeMetrics],
) -> dict[str, dict[str, Any]]:
    """
    グラフ全体のノード指標を状態プッシュペイロードへ射影します。

    :param metrics: ノード名から指標スナップショットへのマッピング
    :return: ノード名から状態辞書へのマッピング
    """
```

ノードごとに以下のフィールドを出力します：

| `NodeMetrics` フィールド | スナップショットキー | 説明 |
|--------------------|--------|------|
| `start_time` | `start_time` | ノードが実行状態に入った壁時計時刻 |
| `end_time` | `end_time` | ノードが実行状態を抜けた壁時計時刻 |
| `status` | `status` | `NodeStatus`（`IntEnum`）。JSON では整数にシリアライズされる |
| `input_total` | `tasks_input` | 入力タスクの総数（外部注入 + 上流） |
| `succeeded` | `tasks_succeeded` | 成功タスク数 |
| `failed` | `tasks_failed` | 失敗タスク数 |
| `skipped` | `tasks_skipped` | スキップタスク数 |
| `processed` | `tasks_processed` | 処理済みタスク数（成功 + 失敗 + スキップ） |
| `pending` | `tasks_pending` | 処理待ちタスク数 |
| `upstream_counts` | `upstream_counts` | 各上流ノードが提供したタスク数 |
| `downstream_counts` | `downstream_counts` | 各下流ノードへ送ったタスク数 |

> `node`、`external_input`、`upstream_input` は個別にはスナップショットに入りません。ノード名はすでに外側のマッピングのキーであり、外部入力 / 上流入力の情報は `tasks_input` に集約されています。

## データフロー

```mermaid
flowchart LR
    V["MetricsView<br/>get_graph_metrics()"] --> M["{node: NodeMetrics}"]
    M --> P["to_status_snapshot()"]
    P --> S["{node: {status, tasks_*, ...}}"]
    S --> T["SnapshotTicker<br/>on_tick"]
    S --> O["PushObserver<br/>GraphEndEvent"]
    T --> Q["PushInlet → PushSpout"]
    O --> Q
```

## 使用例

```python
from celestialflow.reporter.util_snapshot import to_status_snapshot
from celestialflow.runtime.util_types import NodeMetrics, NodeStatus

metrics = {
    "A": NodeMetrics(
        node="A",
        status=NodeStatus.STOPPED,
        start_time=100.0,
        end_time=100.1,
        external_input=2,
        upstream_input=0,
        input_total=2,
        succeeded=2,
        failed=0,
        skipped=0,
        processed=2,
        pending=0,
        upstream_counts={},
        downstream_counts={},
    )
}

print(to_status_snapshot(metrics))
```

出力：

```python
{
    "A": {
        "start_time": 100.0,
        "end_time": 100.1,
        "status": 2,
        "tasks_input": 2,
        "tasks_succeeded": 2,
        "tasks_failed": 0,
        "tasks_skipped": 0,
        "tasks_processed": 2,
        "tasks_pending": 0,
        "upstream_counts": {},
        "downstream_counts": {},
    }
}
```

実際の指標観測者から直接読み取ることもできます：

```python
from celestialflow.observer import MetricsObserver
from celestialflow.reporter.util_snapshot import to_status_snapshot

metrics = MetricsObserver()
snapshot = to_status_snapshot(metrics.get_graph_metrics())
```

## 注意事項

1. **純粋関数**：同じ入力からは常に同じ出力が得られるため、ticker と観測者の 2 つの経路で共有できます。
2. **キー名はレポートプロトコルと結び付いている**：`tasks_input` / `tasks_succeeded` などのキー名はそのまま `/api/push_snapshot` の `snapshot` フィールドに入るため、変更時はリモートサービスと同期する必要があります。
3. **カウントマップは深いコピーをしない**：`upstream_counts` / `downstream_counts` は `NodeMetrics` 内の辞書をそのまま参照します。`NodeMetrics` は不変スナップショットであり、呼び出し側は戻り値のこれら 2 つのマッピングを変更すべきではありません。
4. **`status` は `IntEnum`**：`NodeStatus` は `int` のサブクラスであるため、`requests` の JSON エンコーダで整数にシリアライズされます。
