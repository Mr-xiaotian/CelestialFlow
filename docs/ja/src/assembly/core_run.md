# src/celestialflow/assembly/core_run.py

> 📅 最終更新日: 2026/11/26

`core_run.py` は 2 つの実行期リソース装配コンテキストを実装し、「リモート報告を有効にするかどうか」で分割しています：

- `run_local_resources`：ローカル実行（報告なし）の入口。内部で指標観測者を作成・登録し、`lifecycle` / `log` 観測者を装配し、クロックで呼び出し側から渡されたテンポ hub を駆動します。`TaskExecutor` の単一ノード実行と `report=None` の `TaskGraph` 実行はここを通ります。
- `run_reporting_resources`：リモート報告付きの入口。ローカルリソースに加えて `PushObserver` を追加し、状態スナップショット ticker とタスク注入 ticker をテンポ hub に登録し、呼び出し側から渡された `injection_target` をリモート注入の着地点とします。

両エントリはいずれも `@contextmanager` であり、進入時に観測者 / ticker / クロックを起動し、退出時に固定の逆順で回収します。**`yield None`（lifecycle データベースパスは産出しません）**。

## 公開関数

```python
@contextmanager
def run_reporting_resources(
    observers: ObserverHub,
    tickers: TickHub,
    injection_target: InjectionTarget,
    *,
    log_level: str,
    interval: float,
    report: ReportConfig,
) -> Generator[None, None, None]: ...


@contextmanager
def run_local_resources(
    observers: ObserverHub,
    tickers: TickHub,
    *,
    log_level: str,
    interval: float,
) -> Generator[None, None, None]: ...
```

### パラメータ説明

| パラメータ | 対象エントリ | 型 | 説明 |
|------|---------|------|------|
| `observers` | 両方 | `ObserverHub` | 実行主体自身の観測者 hub。エントリは指標、永続化、報告の観測者をこれに追加する |
| `tickers` | 両方 | `TickHub` | 実行主体自身のテンポ hub。エントリはこれをクロックのルートとして使用し、報告モードでは 2 つの ticker を登録する |
| `injection_target` | 報告エントリ | `InjectionTarget` | タスク注入先。通常は `TaskGraph` 自身。`inject_tasks()` と `inject_terminations()` を実装する必要がある |
| `log_level` | 両方 | `str` | `LogObserver` のフィルタレベル。進入時に `normalize_log_level()` によって大文字に正規化される |
| `interval` | 両方 | `float` | クロックの基準周期（秒）。各 ticker は自身の `tick_period` で実際の周期をスケーリングする |
| `report` | 報告エントリ | `ReportConfig` | リモート報告設定（必須、デフォルト値なし）。アドレスは `report.url` から取得する |

> `log_level` / `interval` / `report` はいずれも**デフォルト値を持たないキーワード引数**です。デフォルト値は上位の実行エントリが提供します：`TaskGraph.run()` / `run_async()` / `restore_db()` と `BaseTaskNode.run()` / `run_async()` / `restore()` は `DEFAULT_LOG_LEVEL` と `DEFAULT_TICK_INTERVAL` を自身のパラメータのデフォルト値とし、明示的にここへ渡します。

### 戻り値と例外

- コンテキストは値を産出しません（`with ...:` に `as` を付けません）。lifecycle データベースのパスは `observers.find(LifecycleObserver)` で取得してください。
- `InvalidOptionError`：`log_level` が `LEVEL_DICT` の許可集合に含まれない。
- `ConfigurationError`：`log_level` が文字列でない（`normalize_log_level()` が送出）、または `interval <= 0`（`TickClock` の構築時に送出）。
- コンテキスト本体で送出された例外は、リソース回収を完了した後にそのまま外へ伝播します。

## 装配内容

| リソース | `run_local_resources` | `run_reporting_resources` |
|------|:---------------------:|:-------------------------:|
| `MetricsObserver`（指標書き込みモデル、内部で作成・登録） | ✅ | ✅ |
| `LifecycleObserver` | ✅ | ✅ |
| `LogObserver(metrics, log_level)` | ✅ | ✅ |
| `PushObserver(session_id, report.url, metrics)` | ❌ | ✅ |
| `SnapshotTicker(metrics, push)` | ❌ | ✅ `tickers` に登録 |
| `InjectionTicker(report.url, session_id, injection_target)` | ❌ | ✅ `tickers` に登録 |
| `TickClock(interval, tickers)` | ✅ | ✅ |

2 つのエントリはいずれも `LifecycleSpout` / `LogSpout` / `LogInlet` / `PushInlet` / `PushSpout` を直接操作しません。これらのオブジェクトは `LifecycleObserver` / `LogObserver` / `PushObserver` ファサードの内部に隠蔽されており、装配層は観測者ファサードとのみやり取りします。

## 起動順序

```mermaid
sequenceDiagram
    autonumber
    participant Caller as 呼び出し側
    participant R as run_*_resources
    participant Hub as ObserverHub
    participant TH as TickHub
    participant Clk as TickClock

    Caller->>R: with に進入（observers / tickers を渡す）
    R->>R: normalize_log_level(log_level)
    R->>R: MetricsObserver / LifecycleObserver / LogObserver を作成
    opt 報告エントリ
        R->>R: session_id(uuid4().hex) を生成<br/>PushObserver を作成
        R->>TH: add_ticker(SnapshotTicker)
        R->>TH: add_ticker(InjectionTicker)
    end
    R->>Hub: add_observer(metrics / lifecycle / log [/ push])
    R->>R: clock = TickClock(interval, tickers)
    R->>Hub: observers.start()
    R->>TH: tickers.start()
    R->>Clk: clock.start()
    R-->>Caller: yield None
    Caller->>R: with から退出
    R->>Clk: clock.stop()
    R->>TH: tickers.stop()
    R->>Hub: observers.stop()
```

登録順序（両者共通）：`MetricsObserver` → `LifecycleObserver` → `LogObserver`（報告エントリではさらに `PushObserver` を追加）。指標書き込みモデルを先に登録し、`LogObserver` と `PushObserver` が指標ビューを読む時点で最新のカウントを取得できることを保証します。

起動順序は **観測者 → ticker リソース → クロック** に固定されます：クロックは最後に起動し、最初の拍が到来する時点で観測者と各 ticker が準備済みであることを保証します（実行期に `TickHub.add_ticker` で追加された ticker も、hub が起動済みの場合は即座に `start()` されます）。

## 収尾順序

```mermaid
flowchart LR
    A["clock.stop()<br/>新しい拍の生成を停止"] --> B["tickers.stop()<br/>各 ticker のリソースを解放"]
    B --> C["observers.stop()<br/>lifecycle / log / push をクローズ"]
```

| 順序 | 操作 | 理由 |
|:----:|------|------|
| 1 | `clock.stop()` | まず時間源を切断し、収尾中にスナップショットや注入リクエストが生成され続けるのを避ける |
| 2 | `tickers.stop()` | 登録の逆順で各 ticker が保持するリソース（実行期に動的追加された ticker を含む）を停止する。個々の失敗は残りの回収を中断しない |
| 3 | `observers.stop()` | すべての観測者を停止する：lifecycle SQLite とログファイルをクローズし、`PushObserver` にプッシュキューを排出させてから HTTP セッションをクローズする |

3 層の `try/finally` が入れ子になっており、`clock.stop()` が例外を送出しても `tickers.stop()` と `observers.stop()` は実行されます。逆に `observers.start()` の段階で失敗しても、後続の `finally` は作成済みのオブジェクトに対して停止を実行します。

## 報告テンポ

`TickClock` は `interval` 秒を基準周期とし、ticker の実際の周期は `interval * tick_period` になります：

| Ticker | `tick_period` | 既定の `interval=1.0` での実際の周期 | 挙動 |
|--------|:-------------:|:------------------------------:|------|
| `SnapshotTicker` | 1（デフォルト値を継承） | 1 秒 | グラフ全体の指標を読み取り、`PushObserver` に状態スナップショットを非同期でプッシュさせる |
| `InjectionTicker` | 5 | 5 秒 | GET `/api/pull_injection` を実行し、タスクと終了シグナルを `injection_target` に渡す |

グラフ終了時の終態スナップショットとセッションオフラインは、`PushObserver` が `GraphEndEvent` で順に補送するため、ticker の次の拍には依存しません。

## 使用例

### ローカル実行（報告なし）

```python
from celestialflow.assembly import run_local_resources
from celestialflow.observer import ObserverHub
from celestialflow.ticker import TickHub

hub = ObserverHub()
tickers = TickHub()

with run_local_resources(hub, tickers, log_level="info", interval=1.0):
    # 実行主体（ノードまたはグラフ）がここで実行され、イベントは hub から
    # MetricsObserver / LifecycleObserver / LogObserver に配信される
    pass
```

### リモート報告を有効化

```python
from collections.abc import Iterable, Mapping
from typing import Any

from celestialflow.assembly import run_reporting_resources
from celestialflow.observer import ObserverHub
from celestialflow.runtime import ReportConfig
from celestialflow.ticker import TickHub


class DemoGraph:
    """InjectionTarget プロトコルを満たす最小のグラフオブジェクト。"""

    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None:
        print("タスク注入:", {node: list(values) for node, values in tasks.items()})

    def inject_terminations(self, nodes) -> None:
        print("終了シグナル注入:", list(nodes))


# 127.0.0.1:5005 で報告サービスが動作していると仮定する。サービスが利用できない場合、
# プッシュ失敗は PushObserver のバックグラウンドスレッドで処理されるだけで、
# タスクグラフの実行は中断されない。
with run_reporting_resources(
    ObserverHub(),
    TickHub(),
    injection_target=DemoGraph(),
    log_level="debug",
    interval=1.0,
    report=ReportConfig("http://127.0.0.1:5005"),
):
    print("グラフ実行中……")
```

### 実行期に ticker を動的追加

```python
from celestialflow.assembly import run_local_resources
from celestialflow.observer import ObserverHub
from celestialflow.ticker import TickEvent, TickHub, Ticker


class Heartbeat(Ticker):
    tick_period = 3

    def on_tick(self, event: TickEvent) -> None:
        print(f"heartbeat seq={event.seq}")


tickers = TickHub()
with run_local_resources(ObserverHub(), tickers, log_level="info", interval=0.5):
    tickers.add_ticker(Heartbeat())  # hub は起動済みのため、追加すると即座に start() される
```

## 注意事項

1. **同じ hub に繰り返し進入しない**：進入のたびに新しい指標 / lifecycle / log（および報告）観測者が追加されるため、繰り返し進入するとカウントが倍増し、ログが重複します。
2. **報告リンクはオンデマンドで装配**：`report=None` の呼び出し側は `run_local_resources` を使用すべきです。この場合 `PushObserver`、`SnapshotTicker`、`InjectionTicker` は作成されず、ネットワーク IO も一切発生しません。どちらのエントリを選ぶかは `TaskGraph._run_resources()` が担当します。
3. **単一ノード実行には注入先がない**：`run_local_resources` は `injection_target` を受け取らないため、独立実行するノードにリモートからタスクが注入されることはありません。
4. **ticker リソースを先に起動し、クロックを後に起動**：最初の拍が到来した時点で各 ticker が準備済みであることを保証します。
5. **収尾段階で例外が発生する可能性がある**：ticker / spout の `stop()` は、バックグラウンドスレッドが期限どおりに終了しない場合に `RuntimeStateError` を送出します。その場合でも後続のクリーンアップは外側の `finally` によって継続されます。
6. **コンテキストは db_path を産出しない**：ライフサイクルデータベースのパスは `LifecycleObserver` が保持しており、観測者 hub の `find(...)` で取得します。
