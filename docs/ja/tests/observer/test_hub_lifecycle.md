# tests/observer/test_hub_lifecycle.py

> 📅 最終更新日: 2026/11/26

## 役割

オブザーバー体系のリソースライフサイクル契約を検証します：`Observer` 基底クラスの `start()` / `stop()` はデフォルトでリソースを保持せず、直接呼び出せます。`ObserverHub` は合成コンテナとして、登録順にオブザーバーを起動し、逆順で停止します。また、起動失敗時には起動済みオブザーバーを逆順でロールバックし、停止失敗時には例外を `ExceptionGroup` に集約しつつ、残りのオブザーバーの回収を中断しません。

## コアテスト対象

| クラス / 関数 | 出所 | 説明 |
|-----------|------|------|
| `Observer` | `celestialflow.observer` | オブザーバー基底クラス。デフォルトの `start()` / `stop()` は空実装 |
| `ObserverHub` | `celestialflow.observer` | オブザーバー分配センター。同時に `Observer` のサブクラスであり、内部オブザーバーの起動・停止を編成する |
| `LifecycleObserver` | 本テストファイル内で定義 | 記録用オブザーバー：`start:<name>` / `stop:<name>` を共有 `log` に追加し、`fail_on_start` / `fail_on_stop` に応じて `RuntimeError` を送出できる |

> 本ファイル内の `LifecycleObserver` はテスト用の記録器にすぎず、`celestialflow.persist.LifecycleObserver`（ライフサイクル永続化オブザーバー）とは同名ですが無関係です。

## テストカバレッジマトリクス

| ケース | カバレッジ目標 |
|------|---------|
| `test_base_observer_start_stop_are_noop` | `Observer().start()` と `Observer().stop()` を直接呼び出せ、リソースを保持せずエラーにもならない |
| `test_hub_starts_in_order_and_stops_in_reverse` | `a`、`b` を登録した後、`hub.start()` は `["start:a", "start:b"]` を生成し、`hub.stop()` は `["stop:b", "stop:a"]` を生成する |
| `test_hub_rolls_back_started_observers_on_start_failure` | `a`（正常）、`b`（`start` が `RuntimeError("b start")` を送出）、`c`（正常）を登録；`hub.start()` は `b start` を送出し、ログは `["start:a", "stop:a"]` となる。すなわち起動済みのものだけを逆順でロールバックし、`c` は一度も起動されない |
| `test_hub_stop_aggregates_failures_and_keeps_stopping` | `a`（正常）、`b`（`stop` が例外を送出）を登録；`hub.stop()` は `ExceptionGroup` を送出し、同時に `a` も停止される（ログは `["stop:a"]`） |

## 主要フロー

```mermaid
sequenceDiagram
    participant C as 呼び出し側
    participant H as ObserverHub
    participant A as observer a
    participant B as observer b
    C->>H: start()
    H->>A: start()
    A-->>H: 成功、started に記録
    H->>B: start()
    B-->>H: 例外を送出
    H->>A: stop()（逆順ロールバック、例外は suppress）
    H-->>C: 元の例外を再送出
```

```mermaid
stateDiagram-v2
    [*] --> Starting: start()
    Starting --> Started: すべての start() が成功
    Starting --> RolledBack: いずれかの start() が失敗
    RolledBack --> [*]: 起動済みを逆順 stop した後、元の例外を送出
    Started --> Stopping: stop()
    Stopping --> [*]: 逆順 stop；失敗は ExceptionGroup に集約
```

## 境界条件と意味論

- **起動順序**：登録順に厳密にオブザーバーのスナップショットを走査します。いずれかのオブザーバーの `start()` が例外を送出すると、以降のオブザーバーは起動されません。
- **起動失敗のロールバック**：起動に成功したオブザーバーに対してのみ逆順で `stop()` を呼び出します。ロールバック中の例外は `suppress` で握りつぶされ、最終的に最初の起動例外を再送出して根本原因を覆い隠さないようにします。
- **停止順序**：登録順の逆順で `stop()` を呼び出し、起動順序と対称です。
- **停止失敗の集約**：個々のオブザーバーの `stop()` が送出した例外は収集するだけで中断せず、すべての処理が終わった後に `ExceptionGroup("failed to stop observers", exceptions)` として一括送出します。
- **明示的なクローズ状態なし**：`ObserverHub` は `closed` フラグを保持せず、`stop()` は繰り返し呼び出せます。そのたびに各オブザーバーの `stop()` を再度逆順で呼び出すため、「繰り返しの起動・停止の安全性」は `Observer.stop()` 実装自身の冪等性に依存します（基底クラスの契約がそう要求しています）。本ファイルは hub 層の繰り返し起動・停止を直接アサートしていません。
- **クローズ後の動作**：`stop()` は登録済みオブザーバーをクリアせず、イベント分配も無効化しません。`on_event()` と `find()` は起動・停止状態の影響を受けません。

## 実行方法

```bash
# すべて実行
pytest tests/observer/test_hub_lifecycle.py -v

# 起動編成関連のケースのみ
pytest tests/observer/test_hub_lifecycle.py -k "start" -v

# 停止編成関連のケースのみ
pytest tests/observer/test_hub_lifecycle.py -k "stop" -v
```

## 注意事項

- ケースは `ObserverHub` を直接構築し、`TaskExecutor` / `TaskGraph` に依存しません。そのため hub 自身の編成ロジックのみをカバーし、実行エントリ（`run_local_resources` / `run_reporting_resources`）における `observers.start()` / `observers.stop()` の呼び出しタイミングには関与しません。
- 共有 `log` リストは 2 回のアサーションの間で `clear()` され、起動シーケンスと停止シーケンスをそれぞれ検証するために使われます。
- 関連実装は `src/celestialflow/observer/core_hub.py`（`start` / `stop`）と `src/celestialflow/observer/core_observer.py`（基底クラスのデフォルト実装）にあります。
