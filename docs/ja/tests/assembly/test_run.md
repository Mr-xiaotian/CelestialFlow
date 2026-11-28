# tests/assembly/test_run.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.assembly.core_run` の 2 つの実行時リソースコンテキストマネージャ——`run_reporting_resources` と `run_local_resources`——のリソースアセンブリ、起動順序、逆順での回収セマンティクスを検証します：

- コンテキストに入るときにオブザーバー、ticker リソース、時計を起動し、退出時は `clock.stop()` → `tickers.stop()` → `observers.stop()` の順で回収する；
- ローカルエントリは内部で `MetricsObserver` を作成し、`LifecycleObserver` / `LogObserver` をアセンブリする；
- レポートエントリはさらに `PushObserver` を作成し、渡された `TickHub` に `SnapshotTicker` / `InjectionTicker` を登録する；
- `log_level` は `normalize_log_level` で正規化され、不正なレベルは `InvalidOptionError` を送出する；
- コンテキスト本体で例外が送出された場合、例外は外へ伝播し、リソースは依然として回収される。

> 現在の実装は `db_path` を産出しません（`yield None`）。旧来の複数のアセンブリエントリは、上表の 2 つのコンテキストマネージャに統合されました。

## コアテスト対象

| オブジェクト | ソース | 説明 |
|------|------|------|
| `run_reporting_resources(observers, tickers, injection_target, *, log_level, interval, report)` | `celestialflow.assembly.core_run` | リモートレポート付きの実行時リソースエントリ |
| `run_local_resources(observers, tickers, *, log_level, interval)` | `celestialflow.assembly.core_run` | ローカル実行時リソースエントリ（ノードの単独実行 / レポート無効） |
| `MetricsObserver` / `ObserverHub` | `celestialflow.observer` | 指標の書き込みモデルと観測者コンテナ |
| `LifecycleObserver` / `LogObserver` | `celestialflow.persist` | 永続化オブザーバー |
| `PushObserver` / `SnapshotTicker` / `InjectionTicker` / `InjectionTarget` | `celestialflow.reporter` | レポートオブザーバー、周期スナップショット、タスク注入 ticker |
| `TickClock` / `TickHub` / `Ticker` / `TickEvent` | `celestialflow.ticker` | 時計、拍 hub、リーフ ticker |
| `ReportConfig` / `DEFAULT_REPORT_URL` | `celestialflow.runtime.core_config` | レポート設定とデフォルトアドレス |
| `InvalidOptionError` | `celestialflow.runtime.util_errors` | 不正な `log_level` に対する期待例外 |

## 主要 fixture とスタブ

| 名前 | 型 | 用途 |
|------|------|------|
| `tmp_path` + `monkeypatch.chdir(tmp_path)` | pytest 内蔵 | 作業ディレクトリを一時ディレクトリへ切り替え、lifecycle sqlite ファイルが一時パスに落ちるようにする |
| `ObserverHub._snapshot()` | テスト対象ライブラリの内部インターフェース | 現在登録済みの観測者タプルを読み取り、数、型、登録内容のアサートに使用 |
| `_InjectionTarget` | テスト内スタブ | `InjectionTarget` プロトコルを満たす最小実装。`inject_tasks` / `inject_terminations` はどちらも何もしない |
| `_LoggingTicker` | テスト内 `Ticker` サブクラス | `start()` / `stop()` で共有リストへ `<name>-start` / `<name>-stop` を書き込む |
| `_RecordingLifecycleObserver` / `_RecordingLogObserver` | テスト内サブクラス | `stop()` をオーバーライドし、`super().stop()` の後に `stopped` リストへ `'lifecycle'` / `'log'` を追加 |
| `_RecordingPushObserver` | テスト内サブクラス | `__init__` / `stop()` をオーバーライドし、`'push'` / `'push-stop'` と実際の `base_url` を記録 |
| `_RecordingClock` | テスト内 `TickClock` サブクラス | `'clock-start'` / `'clock-stop'` を記録 |
| `monkeypatch.setattr(core_run, ...)` | pytest 内蔵 | `core_run` モジュール名前空間の `LifecycleObserver` / `LogObserver` / `PushObserver` / `TickClock` を置き換える |

## テストカバレッジマトリクス

### `TestTickResources` — ローカル拍リソース（2 ケース）

| ケース | カバレッジ目標 |
|------|---------|
| `test_starts_tickers_before_clock_and_stops_in_reverse` | 先に hub 内の ticker を起動し、次に時計を起動する。退出時は先に時計を停止し、次に ticker を停止する |
| `test_add_ticker_while_running_starts_it` | 実行時に起動済みの `TickHub` へ ticker を追加すると、その `start()` が即座に呼ばれ、退出時に回収される |

### `TestReportingResources` — レポートエントリ（9 ケース）

| ケース | カバレッジ目標 |
|------|---------|
| `test_registers_observers` | 入る時に 4 つの観測者を登録する：指標 + lifecycle + log + `PushObserver` |
| `test_registers_report_tickers` | 渡された `TickHub` に `SnapshotTicker` と `InjectionTicker` を登録し、`find()` で取り出せる |
| `test_tick_resources_stop_before_observers` | イベント順序が `push` → `ticker-start` → `clock-start` → `clock-stop` → `ticker-stop` → `push-stop` になる |
| `test_stops_persistence_on_exit` | 退出時に lifecycle / log の両方が `stop()` される |
| `test_cleans_up_when_body_raises` | コンテキスト本体が `RuntimeError` を送出したとき例外が外へ伝播し、永続化オブザーバーは依然として回収される |
| `test_uses_report_url_for_push_observer` | `PushObserver` が `ReportConfig.url` を使用し、退出時に停止される |
| `test_uses_default_url_when_report_has_no_url` | `ReportConfig()` が `DEFAULT_REPORT_URL` で `PushObserver` を構築する |
| `test_log_level_argument` | `log_level='error'` が `'ERROR'` に正規化され、`LogObserver.log_level` に書き込まれる |
| `test_rejects_invalid_log_level` | 不正なレベル（`'VERBOSE'`）がコンテキストに入るとき `InvalidOptionError` を送出する |

### `TestLocalResources` — ローカルエントリ（4 ケース）

| ケース | カバレッジ目標 |
|------|---------|
| `test_registers_metrics_and_persistence` | 内部で `MetricsObserver` を作成し、lifecycle / log と合わせて 3 つの観測者を登録する |
| `test_log_level_argument` | `LogObserver.log_level` が `log_level` 引数に由来し、大文字に正規化される |
| `test_rejects_invalid_log_level` | 不正なレベルが `InvalidOptionError` を送出する |
| `test_stops_persistence_on_exit` | 退出時に lifecycle / log の両方が停止される |

## 主要な動作の詳細

### リソースの登録と起動 / 停止順序

レポートエントリの登録順序は固定です：

1. `MetricsObserver`（エントリ内部で作成）
2. `LifecycleObserver`
3. `LogObserver`
4. `PushObserver`

続いて `tickers` に `SnapshotTicker` と `InjectionTicker` を登録し、最後に `TickClock(interval, tickers)` を作成します。

```mermaid
sequenceDiagram
    participant Ctx as コンテキストマネージャ
    participant Obs as ObserverHub
    participant Tick as TickHub
    participant Clock as TickClock

    Note over Ctx: metrics/lifecycle/log/push を登録
    Note over Ctx: SnapshotTicker / InjectionTicker を登録
    Ctx->>Obs: start()
    Ctx->>Tick: start()
    Ctx->>Clock: start()
    Note over Ctx: yield None
    Note over Ctx: コンテキスト本体の実行 / 例外送出
    Ctx->>Clock: stop()
    Ctx->>Tick: stop()
    Ctx->>Obs: stop()
```

- 起動順序は「オブザーバー → ticker → 時計」であり、最初の拍が到達した時点でレポート経路と各 ticker が準備済みであることを保証します。
- 退出順序は「時計 → ticker → オブザーバー」であり、プッシュ経路が閉じた後にスナップショットがエンキューされるのを避けます。
- `test_tick_resources_stop_before_observers` は `PushObserver` と `TickClock` を置き換え、完全なイベントシーケンスをアサートします。

### `log_level` の正規化

両方のエントリは先頭で `normalize_log_level(log_level)` を呼び出します：空白を除去して大文字に変換し、不正な値は `InvalidOptionError` を送出します。そのため `log_level='error'` は最終的に `LogObserver.log_level == 'ERROR'` として書き込まれます。

### レポート設定の分岐

| `report` の値 | 作成されるプッシュリソース |
|---------------|----------------|
| `ReportConfig()` | `PushObserver(..., DEFAULT_REPORT_URL, metrics)` + `SnapshotTicker` + `InjectionTicker` |
| `ReportConfig(url=...)` | 同上。`base_url` は明示されたアドレスを使用 |

テストは `core_run.PushObserver` を記録用サブクラスに置き換えて構築呼び出しと実際の URL を観測し、実際の HTTP リクエストは送信しません。`PushObserver` 内部で作成されるセッションはその `stop()` 時に閉じられます。`SnapshotTicker` は周期スナップショットを担当し、`InjectionTicker` は注入タスクと終了シグナルのポーリングを担当します。終態スナップショットは `PushObserver` が `GraphEndEvent` で補追します。

### コンテキストの戻り値

両方のエントリとも `yield None` であり、lifecycle データベースのパスを返しません。パスが必要な場合は観測者 hub から `LifecycleObserver` を探し、その `db_path` を読み取ってください。

## 実行方法

```bash
# すべて実行
uv run pytest tests/assembly/test_run.py -v

# レポートエントリのみ
uv run pytest tests/assembly/test_run.py -k "TestReportingResources" -v

# ローカルエントリのみ
uv run pytest tests/assembly/test_run.py -k "TestLocalResources" -v

# 拍リソースのみ
uv run pytest tests/assembly/test_run.py -k "TestTickResources" -v
```

## 注意事項

- テストは実際のタスクグラフを起動せず、リソースのアセンブリとライフサイクルのみを検証します。注入対象には `_InjectionTarget` の空実装を使用します。
- すべての置き換えは `core_run` モジュール名前空間に対して行われます（`monkeypatch.setattr(core_run, 'TickClock', ...)` など）。そのためテスト対象エントリ内部の参照がインターセプトされます。`celestialflow.ticker.TickClock` を直接置き換えても効果はありません。
- 両方のエントリの `log_level` / `interval` はいずれも必須のキーワード引数です。ケースは `DEFAULT_LOG_LEVEL` / `DEFAULT_TICK_INTERVAL` を明示的に渡します。
- イベント順序のアサーションは「オブザーバーが ticker より先、ticker が時計より先に起動し、退出時は逆順」という実装詳細に依存します。アセンブリ順序を変更する場合はテストケースも同期して更新する必要があります。
- 関連実装は `src/celestialflow/assembly/core_run.py` にあり、リソースのセマンティクスは `docs/zh-CN/src/assembly/core_run.md` も参照してください。
