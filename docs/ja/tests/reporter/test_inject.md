# tests/reporter/test_inject.py

> 📅 最終更新日: 2026/11/26

## 役割

`celestialflow.reporter.InjectionTicker` のリモート注入取得挙動を検証します。ハンドラは自身で HTTP セッションを保持し、`tick_period = 5` の拍で `/api/pull_injection` を GET し、返却されたタスクマッピングと終了シグナルのシーケンスを順に `InjectionTarget` へ渡します。同時に、未起動、取得失敗、注入失敗、セッションの冪等な確立 / クローズなどの境界もカバーします。

## コアテスト対象

| オブジェクト | 出所 | 説明 |
|------|------|------|
| `InjectionTicker` | `celestialflow.reporter` | 拍ハンドラ（`Ticker` サブクラス）、`tick_period = 5`；構築引数 `(base_url, session_id, target)` |
| `InjectionTicker.start()` / `stop()` | 同上 | 自身が保持する `requests.Session` を確立 / クローズする。いずれも冪等 |
| `InjectionTicker.on_tick(event)` | 同上 | 発火ごとに取得して注入する；`start` していない場合は `InitializationError`、2xx 以外は `ReporterError` を送出 |
| `InjectionTarget` | `celestialflow.reporter` | プロトコル：`inject_tasks(Mapping[str, Iterable[Any]])` + `inject_terminations(Sequence[str])` |
| `TickEvent` | `celestialflow.ticker` | テストが直接構築し、実際のティッカーに依存しない |
| `InitializationError` / `ReporterError` | `celestialflow.runtime.util_errors` | 未初期化 / 取得失敗の想定例外 |

## 主要なフェイクオブジェクトと補助関数

| 名前 | 用途 |
|------|------|
| `FakeResponse` | 成功レスポンスを模擬：`ok = True`、`status_code = 200`、`json()` は事前設定したペイロードを返す |
| `FakeFailResponse` | 失敗レスポンスを模擬：`ok = False`、`status_code = 500`、`json()` は `{}` を返す（呼ばれてはならない） |
| `FakeSession` | `requests.Session` の代替。`(url, params, timeout)` を `gets` に記録し、`close()` で `closed = True` にする |
| `FakeTarget` | `InjectionTarget` の代替。注入のたびに `tasks` / `terminations` をリストへ追加する |
| `make_event(seq)` | `seq` を指定し、`fired_at` / `wall_time` を `0.0` に固定した `TickEvent` を構築する |
| `RaisingTarget`（ケース内のローカルクラス） | `FakeTarget` を継承し、`inject_tasks` が `RuntimeError("unknown node")` を送出する |
| `RecordingSession`（ケース内のローカルクラス） | 生成されたセッションインスタンスを記録し、`start` / `stop` の冪等性を検証する |

## テストカバレッジマトリクス

| ケース | カバレッジ目標 |
|------|---------|
| `test_injection_handler_pulls_and_injects` | 取得 URL、`session_id` クエリパラメータ、タスクと終了シグナルの注入順序 |
| `test_injection_handler_raises_on_pull_failure` | 2xx 以外で `ReporterError` を送出し、いかなる注入も実行しない |
| `test_injection_handler_propagates_inject_failure` | タスク注入の例外がラップされずに上位へ伝播し、終了シグナルの注入は実行されない |
| `test_injection_handler_tick_period_is_five` | `tick_period == 5`、ヒットする拍が `1, 6, 11` |
| `test_start_creates_session_idempotently` | `start()` を 2 回連続で呼んでもセッションは 1 つだけ生成される |
| `test_stop_closes_session_idempotently` | `stop()` を 2 回連続で呼んでもエラーにならず、セッションはクローズ済み |
| `test_on_tick_without_start_raises` | `start` していないとき `on_tick` は `InitializationError` を送出する |

## 主要な挙動の詳細

### 1 回の成功した取得

```mermaid
sequenceDiagram
    participant H as InjectionTicker
    participant S as requests.Session
    participant G as InjectionTarget

    H->>S: GET {base_url}/api/pull_injection?session_id=...
    S-->>H: 200 + {"tasks": {...}, "terminations": [...]}
    H->>G: inject_tasks(payload.get("tasks", {}))
    H->>G: inject_terminations(payload.get("terminations", []))
```

- **URL**：`f"{base_url}/api/pull_injection"`。
- **クエリパラメータ**：`{"session_id": session_id}` のみ；テストは `params["session_id"] == "g1"` をアサートします。
- **タイムアウト**：モジュール定数 `_PULL_TIMEOUT = 3.0`。`FakeSession.get` はこれを 3 番目の要素として記録します（テストは `_timeout` で受け取るだけで、具体値はアサートしません）。
- **注入順序**：先に `inject_tasks`、後に `inject_terminations`。`tasks` の注入が例外を送出した場合、`terminations` は実行されません。`test_injection_handler_propagates_inject_failure` は `target.terminations == []` をアサートし、同時に `pytest.raises(RuntimeError, match="unknown node")` で元の例外がラップされていないことを確認します。
- **デフォルトキー**：ペイロードにキーがない場合は `.get("tasks", {})` と `.get("terminations", [])` のデフォルト空値を使用します。

### 取得失敗

- `FakeFailResponse.ok is False` のとき、ハンドラは `json()` を呼ぶ前に `ReporterError("Failed to pull task injection: 500")` を送出します。
- テストは `target.tasks == []` かつ `target.terminations == []` をアサートします。つまり失敗経路では中途半端な注入が発生しません。

### 拍のスケーリング

`InjectionTicker.tick_period = 5` で、基底クラスの `Ticker.should_tick` は `(event.seq - 1) % tick_period == 0` を使用します：

| seq | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 | 11 |
|-----|---|---|---|---|---|---|---|---|---|----|----|
| ヒット | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ | ❌ | ❌ | ❌ | ❌ | ✅ |

1 秒基準周期で実行する場合、5 秒ごとに 1 回取得するのに相当します。テストは `range(1, 12)` を直接走査して `should_tick(make_event(seq))` を呼び出し、クロックを起動しません。

### セッションのライフサイクル

- `start()` は `_session is None` のときのみ `requests.Session` を生成し、繰り返し呼んでも重複生成しません。
- `stop()` はセッションをクローズして `None` に戻し、繰り返し呼んでも安全です。
- `on_tick` はセッションが欠落している（未 `start` または `stop` 済み）場合に `InitializationError("injection session is not initialized")` を送出し、ネットワークリクエストを試みません。

## 実行方法

```bash
# すべて実行
uv run pytest tests/reporter/test_inject.py -v

# 失敗経路のみ
uv run pytest tests/reporter/test_inject.py -k "failure or propagates" -v

# ライフサイクルのみ
uv run pytest tests/reporter/test_inject.py -k "start or stop" -v
```

## 注意事項

- すべてのネットワーク相互作用は `FakeSession` に置き換えられ、実際の HTTP リクエストは発生しません。単一ファイルの実行は 1 秒を大きく下回るはずです。
- `InjectionTicker` はセッションの所有権を自身で持ち、呼び出し側が `requests.Session` を管理する必要はありません；テストはモジュールレベルの `requests.Session` を置き換えて生成 / クローズの挙動を観察します。
- `FakeTarget` は注入のたびに完全なオブジェクトを記録するため、`target.tasks == [{"StageA": [1, 2]}]` は「1 回だけ注入された」ことと「ペイロードがそのまま渡された」ことを同時に検証します。
- 関連実装は `src/celestialflow/reporter/core_inject.py`、意味論の説明は `docs/zh-CN/src/reporter/core_inject.md` を参照してください。
