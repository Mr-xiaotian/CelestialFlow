# src/celestialflow/reporter/core_snapshot.py

> 📅 最終更新日: 2026/11/26

`core_snapshot.py` は**周期的な状態スナップショット**を担当します。`SnapshotTicker` は拍 ticker として、拍ごとに `MetricsView` からグラフ全体の指標を読み取り、[`util_snapshot.py`](./util_snapshot.md) の `to_status_snapshot()` で射影したうえでスナップショット sink（通常は [`PushObserver`](./core_push.md)）へ書き込み、バックグラウンドの `PushSpout` が非同期に送信します。

本モジュールはネットワーク IO を一切行わず、グラフ終了時の終態スナップショットも扱いません。終態スナップショットとセッションのオフライン通知は、いずれも `PushObserver` が `GraphEndEvent` で補追します。

## SnapshotSink

```python
class SnapshotSink(Protocol):
    def push_snapshot(self, snapshot: dict[str, dict[str, Any]]) -> None: ...
```

注入対象は `push_snapshot()` を公開するだけでよく、スナップショット ticker を具体的なプッシュ実装から疎結合にできます。`PushObserver` は本プロトコルを満たします。

## SnapshotTicker

```python
class SnapshotTicker(Ticker):
    def __init__(self, metrics_view: MetricsView, sink: SnapshotSink) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
```

| パラメータ | 型 | 説明 |
|------|------|------|
| `metrics_view` | `MetricsView` | 指標の読み取り専用ビュー。通常は `MetricsObserver` |
| `sink` | `SnapshotSink` | スナップショットの書き込み先。通常は `PushObserver` |

`SnapshotTicker` は `Ticker` の `tick_period`（デフォルト `1`、毎拍プッシュ）を継承します。実際の周期は `TickClock.interval × tick_period` で決まります。実行時に `set_tick_period(n)` で頻度を下げることもできます。

### 単一拍のフロー

```mermaid
sequenceDiagram
    autonumber
    participant C as TickClock
    participant T as SnapshotTicker
    participant V as MetricsView
    participant S as SnapshotSink

    C->>T: on_tick(TickEvent)
    T->>V: get_graph_metrics()
    V-->>T: {node: NodeMetrics}
    T->>T: to_status_snapshot(...)
    T->>S: push_snapshot(snapshot)
    Note over S: PushObserver はスナップショットを<br/>SnapshotRecord に包んでエンキューする
```

| メソッド | トリガー条件 | 動作 |
|------|---------|------|
| `on_tick(event)` | ヒットした各拍 | `to_status_snapshot(metrics_view.get_graph_metrics())` → `sink.push_snapshot(snapshot)` |
| `start()` / `stop()` | `TickHub` のライフサイクルで駆動 | オーバーライドしない。`Ticker` の空実装を使用（本 ticker はリソースを保持しない） |

> `event` パラメータは未使用です。トリガーリズムは完全に `tick_period` と時計で決まります。

## 終態スナップショットとの関係

| スナップショット | トリガー元 | 担当オブジェクト |
|------|--------|---------|
| 周期スナップショット | 拍 | `SnapshotTicker`（本ファイル） |
| 終態スナップショット | `GraphEndEvent` | `PushObserver.on_event()`（[`core_push.py`](./core_push.md)） |
| セッションのオフライン通知 | `GraphEndEvent` | `PushObserver.on_event()`。終態スナップショットの直後にエンキュー |

グラフの収尾では時計が即座に停止するため、最終拍とグラフ終了の間の状態変化はどの拍にも捕捉されません。`PushObserver` は `GraphEndEvent` で収束後の終態指標を読み取って 1 回補追し、サーバが完全な終態を取得できるようにします。同じハンドラが連続してエンキューするため、スナップショットは必ず `shutdown_session` より先に送信されます。

## 使用例

以下の例では記録型の sink で射影結果を観察します。ネットワークは関係しません：

```python
from typing import Any

from celestialflow.observer import (
    MetricsObserver,
    NodeEndEvent,
    NodeStartEvent,
    TaskInputEvent,
    TaskSuccessEvent,
)
from celestialflow.reporter import SnapshotTicker
from celestialflow.ticker import TickEvent


class RecordingSink:
    def __init__(self) -> None:
        self.snapshots: list[dict[str, dict[str, Any]]] = []

    def push_snapshot(self, snapshot: dict[str, dict[str, Any]]) -> None:
        self.snapshots.append(snapshot)


metrics = MetricsObserver()
metrics.on_event(
    NodeStartEvent(node="A", execution_mode="serial", max_workers=1, start_time=100.0)
)
metrics.on_event(TaskInputEvent(node="A", task=1, task_repr="1", input_id=1))
metrics.on_event(
    TaskSuccessEvent(
        node="A",
        task=1,
        task_repr="1",
        result=2,
        result_repr="2",
        elapsed=0.1,
        task_id=1,
        success_id=1,
    )
)
metrics.on_event(
    NodeEndEvent(
        node="A",
        execution_mode="serial",
        max_workers=1,
        elapsed=0.1,
        end_time=100.1,
    )
)

sink = RecordingSink()
ticker = SnapshotTicker(metrics, sink)
ticker.on_tick(TickEvent(seq=1, fired_at=0.0, wall_time=0.0))

node = sink.snapshots[0]["A"]
print(node["status"], node["tasks_succeeded"], node["tasks_processed"])
# 2 1 1
```

`PushObserver` と組み合わせると、スナップショットは `PushSpout` のキューに入ります：

```python
from celestialflow.observer import GraphEndEvent, MetricsObserver
from celestialflow.reporter import PushObserver, SnapshotTicker
from celestialflow.ticker import TickEvent

metrics = MetricsObserver()
observer = PushObserver("demo", "http://127.0.0.1:5005", metrics)
ticker = SnapshotTicker(metrics, observer)

ticker.on_tick(TickEvent(seq=1, fired_at=0.0, wall_time=0.0))
observer.on_event(GraphEndEvent(graph="Demo", end_time=1.0, elapsed=1.0))
```

`start()` していない `PushObserver` はネットワークリクエストを発行せず、レコードは spout のキューに残るためオフラインで確認できます。

## 注意事項

1. **読み取り専用ビュー**：ticker は `MetricsView.get_graph_metrics()` を呼ぶだけで指標を変更しません。ログ観測者と同じ `MetricsObserver` を安全に共有できます。
2. **ネットワーク IO を行わない**：`on_tick` は射影とエンキューだけを行います。ネットワークの失敗は `PushSpout` のバックグラウンドスレッドが処理します。
3. **`tick_period` は調整可能**：デフォルトでは毎拍プッシュします。サーバの負荷が大きい場合は `ticker.set_tick_period(n)` で頻度を下げられます。
4. **終態は補追しない**：グラフ終了時の終態スナップショットは `PushObserver` が担当し、本 ticker は周期スナップショットのみを行います。
5. **射影ロジックは `util_snapshot` に集約**：スナップショットのフィールドを変更する場合は `to_status_snapshot()` だけを変えれば、周期スナップショットと終態スナップショットの両方に同時に反映されます。
