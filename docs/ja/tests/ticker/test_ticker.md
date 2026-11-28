# tests/ticker/test_ticker.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.ticker.Ticker` 基底クラスの拍フィルタセマンティクスを検証します：デフォルトの `tick_period`、実行時の `set_tick_period` 後の `should_tick()` 挙動、位相の再アンカー、および非正周期のパラメータ検証。`Ticker` 自体はタイマーのリーフであり、拍を生成せずスレッドも保持しないため、これらのケースはすべて同期的に実行されます。

## コアテスト対象

| オブジェクト | 出所 | 説明 |
|------|------|------|
| `Ticker` | `celestialflow.ticker` | タイマー基底クラス。`tick_period: int = 1` と、デフォルトで空実装の `on_tick` / `start` / `stop` / `handle_exception` を宣言する |
| `Ticker.should_tick(event)` | 同上 | ヒット条件は `(event.seq - 1) % tick_period == 0` |
| `Ticker.set_tick_period(period)` | 同上 | 実行時に周期を変更する。不正な値は `ConfigurationError` を送出し、失敗時は元の値を変更しない |
| `TickEvent` | `celestialflow.ticker` | `seq` がフィルタに参加する；テストでは残りの時刻フィールドを `float(seq)` で埋める |
| `ConfigurationError` | `celestialflow.runtime.util_errors` | 非正周期の想定例外 |

## 主要な補助オブジェクトと関数

| 名前 | 用途 |
|------|------|
| `make_event(seq)` | `seq` を指定し、`fired_at = wall_time = float(seq)` にした `TickEvent` を構築する |
| `BareTicker` | `on_tick` のみを実装する最小サブクラス。`tick_period` を上書きせず、デフォルト値と実行時の調整を観察するために使用 |
| `hit_seqs(ticker, upto)` | `1..upto` の各拍について `ticker.should_tick(make_event(seq))` を呼び、ヒットした番号のリストを返す |

> テストは `TickClock` を起動せず、`TickHub` にも依存せず、基底クラスのメソッドを直接呼び出すだけなので、完全に同期でタイミングの揺らぎがありません。

## テストカバレッジマトリクス

| ケース | カバレッジ目標 |
|------|---------|
| `test_ticker_default_tick_period_is_one` | デフォルト `tick_period == 1`、1〜5 拍のすべてにヒットする |
| `test_set_tick_period_takes_effect_on_should_tick` | `set_tick_period(2)` → `1,3,5,7` にヒット；さらに 3 に設定 → `1,4,7` にヒット |
| `test_set_tick_period_rejects_non_positive` | `set_tick_period(0)` が `ConfigurationError` を送出し、元の値 `3` が保持される |

## 主要な挙動の詳細

### フィルタ式と位相

`should_tick` は `seq - 1` を基準に剰余を取るため、**第 1 拍はどの正しい周期でもヒット**します。周期を調整しても「現在の拍」から数え直すのではなく、`seq == 1` へ再アンカーされます：

| 周期 | ヒット番号（1 始まり） |
|:----:|------------------|
| 1 | 1, 2, 3, 4, 5, 6, 7 |
| 2 | 1, 3, 5, 7 |
| 3 | 1, 4, 7 |

テストはまず `set_tick_period(2)` で `[1, 3, 5, 7]` を検証し、次に `set_tick_period(3)` で `[1, 4, 7]` を検証します——2 回目の調整は `seq` が進んでいない同一オブジェクト上で行われ、結果は依然として `seq == 1` にアンカーされるため、位相は `seq` のみで決まり、呼び出しタイミングとは無関係であることが分かります。

### パラメータ検証

`set_tick_period(0)` は代入前に `ensure_tick_period` で `< 1` を検査し、`ConfigurationError("tick_period must be a positive integer, got 0")` を送出します。テストはまず 3 に設定し、次に例外を発生させ、最後に `ticker.tick_period == 3` をアサートして、失敗した呼び出しが元の状態を汚染しないことを証明します。

```mermaid
flowchart LR
    A[set_tick_period p] --> B{p < 1?}
    B -- はい --> C[raise ConfigurationError]
    B -- いいえ --> D[self.tick_period = p]
    D --> E[should_tick が新しい周期でフィルタ]
    C --> F[元の値を維持]
```

## 実行方法

```bash
# すべて実行
uv run pytest tests/ticker/test_ticker.py -v

# デフォルト値のみ
uv run pytest tests/ticker/test_ticker.py -k "default" -v

# 実行時の調整のみ
uv run pytest tests/ticker/test_ticker.py -k "set_tick_period" -v
```

## 注意事項

- これらのケースの実行時間はミリ秒単位で、バックグラウンドスレッドを待つ必要はありません。
- `BareTicker.on_tick` は空実装で、`should_tick` は基底クラスが提供します；基底クラスがフィルタ式を変更した場合（例えば `seq % period` へ）、本ファイルのヒット列のアサーションは直ちに失敗します。
- `Ticker` の `start` / `stop` のデフォルト実装はリソースを保持しません；実際のリソースを持つタイマー（`TickClock`、`SnapshotTicker`、`InjectionTicker` など）の起動・停止挙動は、それぞれ `test_clock.md`、`test_snapshot.md`、`test_inject.md` でカバーされています。
- 関連実装は `src/celestialflow/ticker/core_ticker.py`、意味論の説明は `docs/zh-CN/src/ticker/core_ticker.md` を参照してください。
