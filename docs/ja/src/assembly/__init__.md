# src/celestialflow/assembly/__init__.py

> 📅 最終更新日: 2026/11/26

`assembly` は CelestialFlow の**実行期リソース装配モジュール**である。1 回の実行に必要な観測者、バックグラウンド永続化とプッシュチャネル、テンポクロックを集中して作成・登録・起動・回収し、`TaskGraph.run()` と `TaskExecutor.run()` がそれぞれライフサイクル管理を重複実装するのを避ける。

モジュールは `core_run.py` 内の 2 つの公開エントリのみを再エクスポートする：

- `run_local_resources`：ローカル実行（報告なし）；
- `run_reporting_resources`：リモート報告付きの実行。

どちらも `contextmanager` であり、`with` 進入時にリソース装配を完了し、終了時に固定順序で収尾する。コンテキストは**値を産出しない**（`yield None`）。

> パッケージレベルの `__init__.py` はこの 2 関数のみをエクスポートする。`assembly` は `celestialflow/__init__.py` から再エクスポートされないため、必要な場合は `celestialflow.assembly` からインポートする。

## エクスポートシンボル

```python
__all__ = [
    "run_local_resources",
    "run_reporting_resources",
]
```

| エクスポートシンボル | 出典 | 説明 |
|---------|------|------|
| `run_local_resources` | `core_run.py` | ローカルリソースコンテキスト：指標、lifecycle、log + テンポクロック。報告とタスク注入には関与しない |
| `run_reporting_resources` | `core_run.py` | 報告リソースコンテキスト：ローカルリソースに加えて `PushObserver`、`SnapshotTicker`、`InjectionTicker` を追加する |

## 装配範囲

| リソース | `run_local_resources` | `run_reporting_resources` |
|------|:---------------------:|:-------------------------:|
| `MetricsObserver`（指標書き込みモデル） | ✅ 内部で作成・登録 | ✅ 内部で作成・登録 |
| `LifecycleObserver` | ✅ | ✅ |
| `LogObserver` | ✅ | ✅ |
| `PushObserver` | ❌ | ✅ |
| `SnapshotTicker` | ❌ | ✅ `tickers` に登録 |
| `InjectionTicker`（`InjectionTarget` と連携） | ❌ | ✅ `tickers` に登録 |
| `TickClock` | ✅ | ✅ |

> `MetricsObserver` は**書き込み専用モデル**である：呼び出し側が渡した `ObserverHub` に登録され、ノードイベントによってカウントが駆動される。その読み取り専用ビューは `LogObserver` と `PushObserver` に渡され、ログ集約と状態スナップショットに使用される。

## 構造関係

```mermaid
flowchart TD
    subgraph Entry["assembly エントリ"]
        RL["run_local_resources<br/>ローカルコンテキスト"]
        RR["run_reporting_resources<br/>報告コンテキスト"]
    end

    subgraph Common["共通部分（両エントリ共通）"]
        M["MetricsObserver<br/>指標書き込みモデル"]
        L["LifecycleObserver<br/>SQLite ライフサイクル"]
        G["LogObserver<br/>テキストログ"]
        C["TickClock<br/>クロック（唯一の時間源）"]
    end

    subgraph Report["報告リンク（報告エントリのみ）"]
        PO["PushObserver<br/>イベントをプッシュレコードに変換"]
        ST["SnapshotTicker<br/>拍ごとのスナップショット"]
        IT["InjectionTicker<br/>拍ごとの注入取得"]
        IH["InjectionTarget<br/>タスクグラフ"]
    end

    RL --> M
    RL --> L
    RL --> G
    RL --> C
    RR --> M
    RR --> L
    RR --> G
    RR --> C
    RR --> Report

    ST -->|push_snapshot| PO
    IT -->|inject_tasks / inject_terminations| IH
    C -->|駆動| ST
    C -->|駆動| IT
```

## 使用例

```python
from celestialflow.assembly import run_local_resources, run_reporting_resources
from celestialflow.observer import ObserverHub
from celestialflow.runtime import ReportConfig
from celestialflow.ticker import TickHub

# 1. ローカル実行：報告なし、ネットワーク IO なし
with run_local_resources(
    ObserverHub(),
    TickHub(),
    log_level="info",
    interval=1.0,
):
    print("ローカル実行期リソースを起動しました")

# 2. 報告を有効化：127.0.0.1:5005 に報告サービスが必要
class DemoGraph:
    def inject_tasks(self, tasks) -> None:
        print("inject tasks:", list(tasks))

    def inject_terminations(self, nodes) -> None:
        print("inject terminations:", list(nodes))


with run_reporting_resources(
    ObserverHub(),
    TickHub(),
    DemoGraph(),
    log_level="debug",
    interval=1.0,
    report=ReportConfig("http://127.0.0.1:5005"),
):
    print("報告付き実行期リソースを起動しました")
```

実行後、カレント作業ディレクトリに以下が生成される：

- `lifecycles/<日付>/flow_lifecycle(<時刻>).sqlite3`
- `logs/flow_log(<日付>).log`

## 注意事項

1. **進入のたびに観測者が追加される**：`MetricsObserver`、`LifecycleObserver`、`LogObserver`（および報告エントリの `PushObserver`）はいずれもエントリが新規作成し、渡された hub に `add_observer()` する。同じ hub でコンテキストに繰り返し進入しないこと。そうしないとカウントの重複や重複書き込みが発生する。
2. **`log_level` はまず正規化される**：大文字小文字を区別せず、前後の空白を除去する。不正なレベルは `InvalidOptionError`、文字列以外は `ConfigurationError` を送出する。
3. **`interval` は正でなければならない**：`TickClock` の構築時に検証され、`<= 0` は `ConfigurationError` を送出する。
4. **報告を処理するのは報告エントリのみ**：`run_local_resources` は `report` と `injection_target` を受け取らず、独立ノードとローカルグラフ実行はリモート報告やタスク注入に関与しない。
5. **コンテキストは db_path を産出しない**：lifecycle データベースのパスが必要な場合は、`observers.find(LifecycleObserver)` で観測者を取り出してからその `db_path` を読む。
6. **収尾順序は固定**：`clock.stop()` → `tickers.stop()` → `observers.stop()`。詳細は [`core_run.md`](./core_run.md) を参照。
