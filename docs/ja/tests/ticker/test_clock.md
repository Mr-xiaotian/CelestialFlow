# tests/ticker/test_clock.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.ticker.TickClock` のエンドツーエンドの時間駆動挙動を検証します：周期トリガーと停止、単一 ticker の直接駆動、ルート ticker の `tick_period` フィルタ、実行時の速度変更、タイムアウトによる拍のスキップ（補発なし）、ticker 例外の隔離、ルートハンドラのフォールバック失敗後も生存すること、および非正周期の検証です。

> 本ファイルは ticker 領域で実際のバックグラウンドスレッドと実時間を使用するテストです；すべての周期は `0.01~0.02` 秒のオーダーで、唯一の遅い拍のスリープは `0.1` 秒であり、`wait_until` / `assert_stays_true` で明確なタイムアウトを設定しているため、全体は数秒以内に完了するはずです。

## コアテスト対象

| オブジェクト | 出所 | 説明 |
|------|------|------|
| `TickClock(interval, root, *, name="ticker")` | `celestialflow.ticker` | `time.monotonic()` で予定時刻をアンカーするバックグラウンド拍クロック。拍ツリー唯一の時間源 |
| `TickClock.start()` / `stop()` / `is_running()` | 同上 | ライフサイクル制御；最初の拍は 1 周期後にトリガーされる；`stop` は最大 5 秒 `join` する |
| `TickClock.get_interval()` / `set_interval(v)` | 同上 | 速度変更；`set_interval` は待機を起床させて予定時刻を再アンカーする |
| `Ticker` / `TickHub` / `TickEvent` | `celestialflow.ticker` | ルート ticker、配信センター、拍イベント |
| `ConfigurationError` | `celestialflow.runtime.util_errors` | 非正周期の想定例外 |
| `DEFAULT_TICK_INTERVAL` | `celestialflow.ticker` | デフォルト基準周期の定数。現在は `1.0` 秒（本ファイルでは直接使用しない） |

## 主要な補助オブジェクトと関数

| 名前 | 用途 |
|------|------|
| `wait_until(cond, *, timeout=5.0, ...)` | `tests/conftest.py` 由来。バックグラウンドスレッドが期待するイベントを生成するまでポーリングし、失敗時は `pytest.fail` |
| `assert_stays_true(cond, *, duration=0.3, ...)` | 一定時間にわたり条件が成立し続けることを検証し、「停止後はもうトリガーされない」ことを確認するために使用 |
| `RecordingTicker` | 受信したすべての `TickEvent` を `events` へ記録する。`tick_period` は基底クラスのデフォルト 1 |
| `StallOnceTicker`（ケース内のローカルクラス） | 最初の拍で `time.sleep(0.1)` して遅延を発生させ、その後は各拍の `fired_at` を記録する |
| `FailingTicker`（ケース内のローカルクラス） | 各拍でカウントして `RuntimeError` を送出し、`handle_exception` が例外を収集する |
| `BadRoot`（ケース内のローカルクラス） | `on_tick` と `handle_exception` がいずれも例外を送出し、クロックの最後の保護層を検証する |

## テストカバレッジマトリクス

| ケース | カバレッジ目標 |
|------|---------|
| `test_clock_fires_periodically_and_stops` | 周期トリガー、`seq` が 1 から連続して増加、停止後に新しい拍が発生しない |
| `test_clock_drives_single_ticker` | hub を迂回して単一 ticker をルートにし、最初の拍が `seq == 1` |
| `test_clock_honors_root_tick_period` | ルート ticker 自身の `tick_period=2` がフィルタに参加し、奇数拍のみを受信する |
| `test_clock_set_interval_takes_effect` | 30 秒周期ではイベントが発生せず、`set_interval(0.02)` の後に直ちにトリガーされる |
| `test_clock_does_not_catch_up_after_slow_tick` | 1 拍の所要時間が周期を超えると拍をスキップし、復帰後に溜まった拍を補発しない |
| `test_clock_continues_after_ticker_exception` | hub が ticker 例外を隔離した場合、クロックは動作を継続する |
| `test_clock_survives_failing_root_handler` | ルート ticker がフォールバックでも例外を送出した場合、クロックはトレースバックを出力して動作を継続する |
| `test_clock_rejects_non_positive_interval` | 構築時と `set_interval` の非正値がいずれも `ConfigurationError` を送出する |

## 主要な挙動の詳細

### 周期トリガーと停止

```python
ticker = RecordingTicker()
hub = TickHub()
hub.add_ticker(ticker)
clock = TickClock(0.02, hub)

clock.start()
wait_until(lambda: len(ticker.events) >= 3, timeout=2.0)
clock.stop()

assert not clock.is_running()
assert [event.seq for event in ticker.events] == list(range(1, len(ticker.events) + 1))
```

- `start()` はバックグラウンドスレッドが生存していない場合にのみ daemon スレッドを生成して起動します；最初の拍は 1 周期全体を待ちます。
- `stop()` は停止フラグを立て、`notify_all` して `join`（最大 5 秒）し、成功後にスレッド参照を空にします；終了できない場合は `RuntimeStateError` を送出します（本ファイルではカバーしていません）。
- 停止後さらに `0.1` 秒観察し、イベント数が変化しないことで、ループが短時間の停止ではなく終了したことを証明します。

### ルート ticker と hub

`TickClock` のルートは `TickHub` でも任意の `Ticker` でもかまいません。各拍でまずルートの `should_tick(event)` を呼び、ヒットした場合のみルートの `on_tick(event)` を呼び出します：

- `test_clock_drives_single_ticker` は `RecordingTicker` をそのままルートにして、hub を経由しなくても拍を受信できることを検証します。
- `test_clock_honors_root_tick_period` はルート ticker を周期 2 に設定し、すべての `event.seq % 2 == 1` をアサートします。

### 実行時の速度変更

```python
clock = TickClock(30.0, ticker)
clock.start()
assert ticker.events == []      # 30 秒周期なので、短時間ではトリガーされないはず
clock.set_interval(0.02)
wait_until(lambda: len(ticker.events) >= 1, timeout=2.0)
```

`set_interval` は条件変数の保護下で `_interval` を更新して `notify_all` します；ループは起床後に新しい周期を読み、すでに時刻に達していれば直ちにトリガーし、そうでなければ再び待機します。テストは最後に `clock.get_interval() == 0.02` をアサートします。

### タイムアウトによる拍のスキップ

`TickClock` の周期は `0.01` 秒で、`StallOnceTicker` の最初の拍は `0.1` 秒スリープします。ループの計算は次の通りです：

```text
lateness = fired - scheduled
skipped  = int(lateness // interval)   # lateness > 0 のとき
prev_fire = scheduled + skipped * interval
```

復帰後、クロックは予定時刻を現在時刻より後ろへ進め、溜まった拍を補発しません。テストは隣接する `fired_at` の最小間隔が `> 0.001` であることで、「復帰瞬間に連続補発する」現象がないことを証明します。

### 例外の隔離とフォールバック

| シナリオ | 挙動 |
|------|------|
| hub 内の ticker が例外を送出 | hub が捕捉してその ticker の `handle_exception` を呼び、残りの ticker への配信は影響を受けない |
| ルート ticker の `handle_exception` がさらに送出 | クロックが捕捉してトレースバックを出力しループを継続する。スレッドが静かに死んで永久に停止することはない |
| ルートが hub で子 ticker のフォールバックも送出 | hub の `handle_exception` がフォールバックする（`test_hub.md` 参照） |

`test_clock_continues_after_ticker_exception` は `ticker.count >= 3 and len(ticker.errors) >= 3` を待ち、`clock.is_running()` が依然として真であることをアサートします。

`test_clock_survives_failing_root_handler` は `capsys` で標準エラーに `"also boom"` が現れるのを待ち、同時にクロックがまだ動作していることをアサートします。

```mermaid
sequenceDiagram
    participant C as TickClock
    participant R as ルート Ticker
    participant H as TickHub
    participant T as 子 Ticker

    C->>R: should_tick(event)
    C->>R: on_tick(event)
    R->>H: on_tick(event)
    H->>T: on_tick(event)
    T-->>H: raise RuntimeError
    H->>T: handle_exception(err)
    H-->>R: 戻る
    Note over C: ループは継続
```

### パラメータ検証

- `TickClock(0.0, ticker)` は構築時に `ConfigurationError` を送出します；`interval <= 0` は一律で拒否されます。
- `clock.set_interval(-1.0)` も同様に `ConfigurationError` を送出し、現在の周期を変更しません。

## 実行方法

```bash
# すべて実行
uv run pytest tests/ticker/test_clock.py -v

# ライフサイクルのみ
uv run pytest tests/ticker/test_clock.py -k "fires or single or drives" -v

# 速度変更と拍のスキップのみ
uv run pytest tests/ticker/test_clock.py -k "interval or catch_up" -v

# 例外の隔離のみ
uv run pytest tests/ticker/test_clock.py -k "exception or failing_root" -v
```

## 注意事項

- すべてのバックグラウンドスレッドは `try/finally` 内で `stop()` され、ケース失敗後のスレッドリークを防ぎます。
- アサートは正確なトリガー回数に依存せず、`>=` や「すべて奇数」といった安定した性質のみを使用します；タイムアウトは一律 `wait_until` で制御し、固定の `sleep` を避けます。
- `assert_stays_true(duration=0.1)` は停止後にもうトリガーされないことを確認するために使用します；マシンのスケジューリングで誤検知が起きた場合は、アサートを緩めるのではなく実装を調整すべきです。
- `TickClock.stop()` は未起動（`_thread is None`）の場合は何もしません；5 秒以内に終了できないスレッドに対しては `RuntimeStateError` を送出します。
- 関連実装は `src/celestialflow/ticker/core_clock.py`、意味論の説明は `docs/zh-CN/src/ticker/core_clock.md` を参照してください。
