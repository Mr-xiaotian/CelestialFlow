# tests/ticker/test_hub.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.ticker.TickHub` の配信、検索、登録検証、ライフサイクルのセマンティクスを検証します：

- 同じ拍を登録済みのすべての ticker へファンアウトし、各 ticker が自身の `tick_period` に従って独立にフィルタする；
- 実行時の `set_tick_period` が直ちに後続の配信へ影響する；
- ネストした hub が段階的にフィルタした後、拍を下層の ticker へ届ける；
- `find` は本層を優先し、次にネストした hub へ再帰する；`in` は直接登録のみを判定する；
- 自身の登録、循環参照、重複登録、不正な `tick_period` を拒否する；
- 起動は登録順、停止は逆順で行い、起動失敗時はロールバックし、停止失敗時は `ExceptionGroup` に集約する；
- 実行中に ticker を追加 / 削除すると、そのリソースを即座に起動 / 解放する。

## コアテスト対象

| オブジェクト | 出所 | 説明 |
|------|------|------|
| `TickHub` | `celestialflow.ticker` | `Ticker` サブクラス。子 ticker のタプルを保持し、コピーオンライトで更新する |
| `TickHub.add_ticker(ticker)` | 同上 | 周期、循環参照、重複登録を検証してから追加する；hub が起動済みなら先に `ticker.start()` を呼ぶ |
| `TickHub.remove_ticker(ticker)` | 同上 | 登録解除；hub が起動済みなら直ちに `ticker.stop()` を呼ぶ；未登録なら `ConfigurationError` を送出 |
| `TickHub.on_tick(event)` | 同上 | スナップショットを走査し、フィルタ後に `on_tick` を呼ぶ；例外はその ticker の `handle_exception` へ渡し、さらに送出された場合は hub がフォールバックする |
| `TickHub.find(type)` | 同上 | まず本層、次に登録順でネストした hub へ再帰し、`isinstance` でマッチする |
| `TickHub.__contains__` | 同上 | 直接登録のみを判定し、再帰しない |
| `TickHub.start()` / `stop()` | 同上 | 冪等なライフサイクル；起動失敗時は逆順ロールバック、停止失敗時は `ExceptionGroup` に集約 |
| `Ticker` | `celestialflow.ticker` | タイマー基底クラス、`tick_period` のデフォルトは 1 |
| `ConfigurationError` | `celestialflow.runtime.util_errors` | 登録 / 登録解除が不正なときの想定例外 |

## 主要なフェイクオブジェクトと補助関数

| 名前 | 用途 |
|------|------|
| `make_event(seq)` | `seq` を指定し、`fired_at` / `wall_time` をいずれも `float(seq)` にした `TickEvent` を構築する |
| `RecordingTicker(tick_period=1)` | `__init__` 内で `self.tick_period` を直接代入し（`set_tick_period` を経由しない）、ヒットした `event.seq` を `seqs` へ追加する |
| `LifecycleTicker(log, name, *, fail_on_start=False, fail_on_stop=False)` | `start:name` / `stop:name` を記録し、必要に応じて起動時または停止時に `RuntimeError` を送出する。ライフサイクル順序とロールバックの検証に使用 |
| `FailingTicker`（ケース内のローカルクラス） | `on_tick` が `RuntimeError("boom")` を送出し、`handle_exception` を上書きして例外を収集する |
| `BadTicker` / `RecordingHub`（ケース内のローカルクラス） | ticker のコールバックとフォールバックがいずれも例外を送出し、hub が `handle_exception` を上書きしてフォールバック例外を収集する |
| `SpecialTicker`（ケース内のローカルクラス） | `RecordingTicker` サブクラス。`find` の `isinstance` マッチを検証する |

## テストカバレッジマトリクス

| グループ | ケース | カバレッジ目標 |
|------|------|---------|
| 配信 | `test_hub_fans_out_to_all_tickers` | 2 つの ticker が単一の拍で `seq == 1` を受信する |
| 配信 | `test_hub_filters_by_tick_period` | 周期 1 と 2 がそれぞれ `[1,2,3,4,5]` / `[1,3,5]` にヒットする |
| 配信 | `test_hub_picks_up_runtime_tick_period_change` | 実行中に周期 3 へ変更すると、累計ヒットが `[1,2,3,4,7]` になる |
| 配信 | `test_hub_forwards_to_nested_hub` | 外側 hub → 周期 2 の内側 hub → 周期 3 の ticker で、`[1,7]` にヒットする |
| 配信 | `test_hub_isolates_ticker_exceptions` | 失敗した ticker の例外は自身で収集され、後続の ticker もその拍を受信する |
| 配信 | `test_hub_backstops_ticker_exception` | ticker の `handle_exception` がさらに送出した場合に hub がフォールバックし、後続の ticker は影響を受けない |
| 検索 | `test_hub_find_returns_direct_ticker` | 本層に直接登録されたマッチする ticker を返す |
| 検索 | `test_hub_find_recurses_into_nested_hub` | 本層でヒットしない場合にネストした hub へ再帰する |
| 検索 | `test_hub_find_prefers_direct_registration` | 本層の直接登録がネストした hub 内のマッチ項目より優先される |
| 検索 | `test_hub_find_matches_subclass` | `find(Ticker)` が `RecordingTicker` サブクラスにヒットする |
| 検索 | `test_hub_find_returns_none_when_missing` | マッチがない場合は `None` を返す |
| 検索 | `test_hub_contains_reports_direct_registration` | `in` は直接登録のみを判定し、ネストした hub へ再帰しない |
| 登録 | `test_hub_rejects_self_registration` | `hub.add_ticker(hub)` が `ConfigurationError` を送出する |
| 登録 | `test_hub_rejects_cycle_registration` | `a → b` の後に `b.add_ticker(a)` が `ConfigurationError` を送出する |
| 登録 | `test_hub_rejects_duplicate_registration` | 同じ ticker の重複登録が `ConfigurationError` を送出する |
| 登録 | `test_hub_rejects_invalid_tick_period` | `tick_period=0` の ticker を登録すると `ConfigurationError` を送出する |
| 登録 | `test_hub_remove_ticker` | 登録解除後は配信されず、再登録も可能 |
| 登録 | `test_hub_remove_unknown_ticker_raises` | 未登録の ticker を登録解除すると `ConfigurationError` を送出する |
| ライフサイクル | `test_hub_starts_in_order_and_stops_in_reverse` | 起動順は `a,b`、停止順は `b,a` |
| ライフサイクル | `test_hub_start_and_stop_are_idempotent` | 繰り返しの起動 / 停止でリソースを重複して触らない |
| ライフサイクル | `test_hub_rolls_back_started_tickers_on_start_failure` | `b` の起動失敗時に起動済みの `a` を逆順でロールバックし、`c` は起動しない |
| ライフサイクル | `test_hub_start_retry_after_failure_starts_all_tickers` | 起動失敗後に再度起動すると、すべての ticker を再試行する |
| ライフサイクル | `test_hub_stop_aggregates_failures_and_keeps_stopping` | 1 つの ticker の停止失敗が残りの回収を中断せず、最終的に `ExceptionGroup` を送出する |
| ライフサイクル | `test_hub_add_ticker_while_started_starts_resources` | 実行中に追加した ticker のリソースを即座に起動する |
| ライフサイクル | `test_hub_remove_ticker_while_started_stops_resources` | 実行中に外した ticker のリソースを即座に解放する |

## 主要な挙動の詳細

### 配信とフィルタ

`TickHub.on_tick` は `_snapshot()`（現在の ticker タプルの参照）を走査し、各 ticker についてまず `should_tick(event)` を呼び、ヒットした場合のみ `on_tick(event)` を呼び出します。周期のセマンティクスは完全に `Ticker` が提供します：

```text
should_tick(event) == (event.seq - 1) % tick_period == 0
```

したがって第 1 拍はどの正しい周期でもヒットします。`test_hub_filters_by_tick_period` は `seq = 1..5` を投函します：

| ticker | `tick_period` | ヒット列 |
|--------|:-------------:|----------|
| `every` | 1 | 1, 2, 3, 4, 5 |
| `every_other` | 2 | 1, 3, 5 |

### 実行時の調整

まず周期 1 で `1..3` を投函し、ticker は `[1,2,3]` を記録します；その後 `ticker.set_tick_period(3)` を呼び、`4..9` を投函します。フィルタ式により `4` と `7` がヒットし、最終的に `seqs == [1, 2, 3, 4, 7]` になります。

### ネストした hub

`test_hub_forwards_to_nested_hub` は 3 層を構築します：

```text
outer(period=1) → inner(period=2) → ticker(period=3)
```

外層は毎拍転送します；内層は `(seq-1) % 2 == 0` で `1,3,5,7,9` にヒットします；ticker はさらに `(seq-1) % 3 == 0` でフィルタし、両方を同時に満たすのは `1` と `7` だけです（周期の合成は `lcm(2,3)=6` に等しい）。

```mermaid
flowchart LR
    E[TickEvent] --> H[TickHub.on_tick]
    H --> S["_snapshot() タプル"]
    S --> F1{ticker.should_tick?}
    F1 -- いいえ --> N[スキップ]
    F1 -- はい --> O[ticker.on_tick]
    O -- 例外を送出 --> X[ticker.handle_exception]
    X -- さらに送出 --> Y[hub.handle_exception がフォールバック]
```

### 検索のセマンティクス

- **`find`**：まず本層を走査し、ヒットすれば即座に返します；ヒットしない場合は登録順でネストした hub へ再帰するため、呼び出し側に近い登録ほど優先されます；マッチには `isinstance` を使用し、サブクラスのインスタンスもヒットします；ツリー全体にマッチがなければ `None` を返します。
- **`in`**：本層のタプル内のオブジェクト同一性のみを比較し、ネストした hub へ再帰しません。テストでは ticker は内層に登録され、`ticker in inner` が真、`ticker not in outer` が真、`inner in outer` が真です。

### 登録の検証

- **不正な周期**：`add_ticker` はまず `ensure_tick_period(ticker.tick_period)` を呼び、`tick_period < 1` なら直接 `ConfigurationError` を送出します。
- **自身の登録**：`ticker is self` のとき `ConfigurationError("cannot register a TickHub into itself")` を送出します。
- **循環参照**：登録対象が `TickHub` の場合のみ深さ優先で走査します。テストはまず `a → b` を確立し、次に `b → a` を試みます；登録対象の `a` からその子孫（`b` を含む）を走査し、`self`（すなわち `b`）がすでに連鎖内にあることを見つけて循環になると判断します。走査は `seen` 集合で重複訪問を避けます。
- **重複登録**：オブジェクト同一性で確認し、登録済みなら `ConfigurationError("ticker is already registered")` を送出します。

### ライフサイクル

| シナリオ | 挙動 |
|------|------|
| `start()` | 冪等；登録順に 1 つずつ `ticker.start()` を呼ぶ；いずれかが失敗したら起動済みを逆順で `stop()` し（例外は `suppress`）、起動フラグをリセットして元の例外を再送出する |
| `stop()` | 冪等；登録の逆順に 1 つずつ `ticker.stop()` を呼ぶ；単一の失敗が残りの回収を中断せず、すべて完了後に例外を `ExceptionGroup("failed to stop tickers", ...)` に集約して送出する |
| 起動後の `add_ticker` | まず新しい ticker のリソースを起動し、その後タプルへ公開する |
| 起動後の `remove_ticker` | まずタプルから外し、その後そのリソースを停止する |

`test_hub_start_retry_after_failure_starts_all_tickers` は初回の起動失敗後に `failing._fail_on_start` を `False` に戻し、再度 `start()` するとすべての ticker を再走査し、ログは `["start:a", "stop:a", "start:a", "start:b"]` になります。

## 実行方法

```bash
# すべて実行
uv run pytest tests/ticker/test_hub.py -v

# 配信とフィルタのみ
uv run pytest tests/ticker/test_hub.py -k "fans_out or filters or runtime or nested" -v

# 検索のみ
uv run pytest tests/ticker/test_hub.py -k "find or contains" -v

# 登録の検証のみ
uv run pytest tests/ticker/test_hub.py -k "rejects or remove" -v

# ライフサイクルのみ
uv run pytest tests/ticker/test_hub.py -k "start or stop or while_started" -v
```

## 注意事項

- すべてのケースは `hub.on_tick(...)` を直接呼び出し、バックグラウンドスレッドを起動しないため、実行時間はミリ秒単位です。
- `RecordingTicker` は `__init__` 内で `self.tick_period` を直接書き込み、`set_tick_period` の検証を迂回します；そのため `tick_period=0` を構築でき、`add_ticker` の登録時検証を確認するために使用されます。
- コピーオンライト設計は本ファイルで並行安全性を直接アサートしておらず、登録 / 配信の挙動を通じて間接的にのみカバーしています。
- `LifecycleTicker` は `tick_period` を上書きせず、基底クラスのデフォルト値 1 を使用します；その `start` / `stop` の上書きはログ記録または例外送出のみで、実際のリソースは保持しません。
- 関連実装は `src/celestialflow/ticker/core_hub.py`、意味論の説明は `docs/zh-CN/src/ticker/core_hub.md` を参照してください。
