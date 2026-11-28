# src/celestialflow/reporter/core_inject.py

> 📅 最終更新日: 2026/11/26

`core_inject.py` は**リモートタスク注入**を実装します。`InjectionTicker` は拍 ticker として、固定の拍数ごとにリモートサービスから注入待ちのタスクと終了シグナルを取得し、`InjectionTarget`（通常は `TaskGraph`）に渡します。

ハンドラは HTTP セッションを自前で保持します。`start()` で確立し、`stop()` で閉じるため、呼び出し側が管理する必要はありません。

## コアオブジェクト

| オブジェクト | 型 | 責務 |
|------|------|------|
| `InjectionTarget` | `Protocol` | 注入対象の最小インターフェース。2 つの注入メソッドのみを要求 |
| `InjectionTicker` | `Ticker` サブクラス | `tick_period=5` 拍ごとに注入エンドポイントへ GET し、対象を呼び出す |
| `_PULL_TIMEOUT` | モジュール定数 | 単一取得のタイムアウト。`3.0` 秒 |

## InjectionTarget

```python
class InjectionTarget(Protocol):
    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None: ...

    def inject_terminations(self, nodes: Sequence[str]) -> None: ...
```

| メソッド | パラメータ | 説明 |
|------|------|------|
| `inject_tasks` | `Mapping[str, Iterable[Any]]` | ノード名からタスクのイテラブルへのマッピング。各値は 1 回だけ走査されるべき |
| `inject_terminations` | `Sequence[str]` | 終了シグナルを注入する必要があるノード名のシーケンス |

> このプロトコルは意図的に注入セマンティクスのみを公開し、ノードコンテナや永続化の詳細は公開しません。これによりレポートモジュールはグラフ構造と疎結合になります。`TaskGraph` はちょうどこの 2 つのメソッドを実装しているため、そのまま `target` として使用できます。

## InjectionTicker

```python
class InjectionTicker(Ticker):
    tick_period: int = 5

    def __init__(
        self,
        base_url: str,
        session_id: str,
        target: InjectionTarget,
    ) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def on_tick(self, event: TickEvent) -> None: ...
```

| パラメータ | 説明 |
|------|------|
| `base_url` | リモートサービスのベースアドレス。例：`http://127.0.0.1:5005` |
| `session_id` | レポートのセッション識別子。クエリパラメータ `session_id` として送信 |
| `target` | 注入対象。通常はタスクグラフ |

### ライフサイクル

| メソッド | 挙動 |
|------|------|
| `start()` | `requests.Session` を確立する。既に存在する場合は重複作成しない（冪等） |
| `stop()` | セッションを閉じて空にする。未作成の場合はそのまま戻る（冪等） |
| `on_tick(event)` | 現在のセッションで取得と注入を行う。セッションが存在しない場合は `InitializationError` を送出 |

> `TickHub.start()` は時計の起動前に `start()` を呼び出すため、最初の拍が到達した時点でセッションは準備済みです。`TickHub.stop()` は逆順で `stop()` を呼び出してセッションを閉じます。

### 拍のスケーリング

`tick_period = 5` は「5 拍ごとに 1 回実行する」ことを意味します。実際の周期は `TickClock` の基準周期で決まります：

| `TickClock.interval` | 実際の取得周期 |
|:--------------------:|:------------:|
| `1.0` 秒（デフォルト） | 5 秒 |
| `0.5` 秒 | 2.5 秒 |
| `2.0` 秒 | 10 秒 |

フィルタは `Ticker.should_tick()` を使用します：`(seq - 1) % tick_period == 0` のため、1、6、11… 拍目がヒットします（位相は `seq == 1` に固定）。

### 単一拍のフロー

```mermaid
sequenceDiagram
    autonumber
    participant C as TickClock / TickHub
    participant T as InjectionTicker
    participant S as requests.Session
    participant R as リモートサービス
    participant G as InjectionTarget

    C->>T: on_tick(event)
    alt セッション未初期化
        T-->>C: raise InitializationError
    else start 済み
        T->>S: get(base_url + "/api/pull_injection", params={session_id}, timeout=3.0)
        S->>R: GET /api/pull_injection?session_id=...
        R-->>S: JSON {tasks, terminations}
        S-->>T: Response
        alt not res.ok
            T-->>C: raise ReporterError
        else res.ok
            T->>T: payload = res.json()
            T->>G: inject_tasks(payload.get("tasks", {}))
            T->>G: inject_terminations(payload.get("terminations", []))
        end
    end
```

### 期待されるレスポンス構造

```json
{
  "tasks": {
    "A": [1, 2, 3],
    "B": ["x"]
  },
  "terminations": ["A"]
}
```

- `tasks`：省略時は `{}`；
- `terminations`：省略時は `[]`；
- どちらのキーもサーバ側が決め、ハンドラはそれを取り出してそのまま対象へ渡すだけです。

### 例外セマンティクス

| 状況 | 挙動 |
|------|------|
| ハンドラがまだ `start()` していない | `InitializationError("injection session is not initialized")` を送出 |
| HTTP レスポンスが 2xx 以外 | `ReporterError("Failed to pull task injection: <status>")` を送出 |
| 接続失敗 / タイムアウト | `requests` 自身の例外がそのまま送出される |
| `inject_tasks()` が例外を送出 | 例外はそのまま送出され、`inject_terminations()` は**実行されない** |
| ハンドラの例外 | 所属する `TickHub` が捕捉して `handle_exception()` に渡し（デフォルトはトレースバック出力）、後続の拍は継続する |

> ハンドラ自体にリトライや重複排除のロジックはありません。取得失敗は現在の拍にのみ影響し、次の拍で再要求します。サーバ側は同じ `session_id` における注入エンドポイントの冪等性を保証するか、重複配信を自前で処理する必要があります。

## 使用例

以下の例では最小限のスタブで HTTP セッションとグラフを置き換え、1 回の取得と注入を示します。例はテスト用スタブを内部セッションに代入しており、オフラインでのデモ専用です。本番環境では `start()` が実際のセッションを作成します：

```python
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from celestialflow.reporter import InjectionTicker
from celestialflow.ticker import TickEvent


class StubResponse:
    ok = True
    status_code = 200

    def json(self) -> dict[str, Any]:
        return {
            "tasks": {"A": [1, 2]},
            "terminations": ["A"],
        }


class StubSession:
    def get(self, url, params=None, timeout=None):
        print("GET", url, params, timeout)
        return StubResponse()


class DemoGraph:
    def inject_tasks(self, tasks: Mapping[str, Iterable[Any]]) -> None:
        print("tasks:", {node: list(values) for node, values in tasks.items()})

    def inject_terminations(self, nodes: Sequence[str]) -> None:
        print("terminations:", list(nodes))


ticker = InjectionTicker(
    base_url="http://127.0.0.1:5005",
    session_id="session-1",
    target=DemoGraph(),
)
ticker._session = StubSession()  # オフラインデモ用。本番環境では ticker.start() を使用する

# seq=5 は tick_period=5 の拍にヒットする
ticker.on_tick(TickEvent(seq=5, fired_at=4.0, wall_time=0.0))
```

出力：

```text
GET http://127.0.0.1:5005/api/pull_injection {'session_id': 'session-1'} 3.0
tasks: {'A': [1, 2]}
terminations: ['A']
```

## 注意事項

1. **セッションは自己管理**：`InjectionTicker` は `start()` でセッションを作成し、`stop()` で閉じます。呼び出し側がセッションを渡したり閉じたりしないでください。
2. **`event` パラメータは未使用**：`on_tick(event)` のトリガーリズムは完全に `tick_period` で制御され、ハンドラは `TickEvent` のフィールドを読みません。
3. **`target` の `inject_tasks` 引数型は `Mapping[str, Iterable[Any]]`**：値は range、ジェネレータ、リストなど任意のイテラブルですが、1 回しか消費されません。
4. **注入失敗は自動ロールバックしない**：`inject_tasks()` が一部注入した後に例外を送出した場合、注入済みのタスクはグラフに残ります。これは対象オブジェクト自身のセマンティクスであり、ハンドラは関与しません。
5. **グラフレベルでのみ有効**：`run_local_resources()`（単独ノード、レポートを有効化していないグラフ）は注入 ticker をアセンブリしません。作成するのは `run_reporting_resources()` だけです。
