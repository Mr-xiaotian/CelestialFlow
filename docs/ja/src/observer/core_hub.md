# src/celestialflow/observer/core_hub.py

> 📅 最終更新日: 2026/11/26

`core_hub.py` は観測者の**ディスパッチセンター** `ObserverHub` を定義します。これ自体も `Observer` であり、受け取った各イベントを登録順に登録済みの観測者へ転送し、型ごとに観測者を検索する `find()` を提供し、さらに `start()` / `stop()` を通じて下流観測者リソースの起動停止を一元的に編成します。ノードと各下流観測者の間のブロードキャストハブです。

## ObserverHub

```python
class ObserverHub(Observer):
    def __init__(self) -> None: ...

    def add_observer(self, observer: Observer) -> None: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...

    def find[O: Observer](self, observer_type: type[O]) -> O | None: ...

    def on_event(self, event: Event) -> None: ...
```

## イベントディスパッチ

`on_event` は現在の観測者スナップショットを走査し、各観測者に対して `observer.on_event(event)` を呼び出します。ある観測者のコールバックが例外を送出した場合、その観測者自身の `handle_exception` に処理を渡します。`handle_exception` 自身がさらに例外を送出した場合、hub 自身の `handle_exception` が最終フォールバックとなります。どちらの場合も他の観測者への配信を中断せず、フレームワークの実行経路へも逃げません。

```python
def on_event(self, event: Event) -> None:
    for observer in self._snapshot():
        try:
            observer.on_event(event)
        except Exception as exception:
            try:
                observer.handle_exception(exception)
            except Exception as fallback:
                self.handle_exception(fallback)
```

> エントリが `on_event` の 1 つだけであるため、新しいイベント型を追加しても hub を変更する必要はありません。すべての観測者がすべてのイベントを受け取り、それぞれ `match` の分岐で処理します。

## 登録とコピーオンライト

観測者リストは **copy-on-write（コピーオンライト）** を採用します：

- 書き込み側は `add_observer()` で `_write_lock` の保護下、新しい不変タプルで `_observers` を丸ごと置き換えます；
- 読み取り経路 `_snapshot()` は現在の参照を直接返し、ロックもコピーもしません；
- タプルが不変であり、かつ CPython の属性読み取りと置き換えが tear しないため、読み取るのは常に何らかの完全なバージョンのスナップショットであり、イテレーション中に並行変更を心配する必要はありません。

```python
def add_observer(self, observer: Observer) -> None:
    self._reject_cycle(observer)
    with self._write_lock:
        self._observers = (*self._observers, observer)
```

### 循環参照の拒否

`add_observer` は先に `_reject_cycle` を呼び出し、hub の循環参照を形成する登録を拒否します（配信時の無限再帰を防ぐため）：

- `observer is self` の場合、`ConfigurationError` を送出します；
- `observer` が `ObserverHub` の場合、その観測者ツリーに沿って DFS で（直接的・間接的に）現在の hub をすでに保持しているか検査し、保持していれば `ConfigurationError` を送出します。

## ライフサイクル

hub は同時に、下流観測者リソースの統一的な起動停止エントリとして、登録順に各観測者の `start()` / `stop()` を編成します：

| メソッド | 呼び出し順序 | 例外時の動作 |
|------|---------|---------|
| `start()` | 登録の**正順**に `observer.start()` を 1 つずつ呼び出す | ある観測者の起動が失敗した場合、起動済みの観測者に対して**逆順**で `stop()` を呼び出してロールバックし（ロールバック中の例外は握りつぶす）、その後で元の例外を再送出する；未起動の観測者は処理されない |
| `stop()` | 登録の**逆順**に `observer.stop()` を 1 つずつ呼び出す | 単一観測者の例外は他の観測者の回収を中断しない；すべて処理した後、例外が存在すれば `ExceptionGroup("failed to stop observers", exceptions)` に集約して送出する |

```python
def start(self) -> None:
    started: list[Observer] = []
    try:
        for observer in self._snapshot():
            observer.start()
            started.append(observer)
    except Exception:
        for observer in reversed(started):
            with suppress(Exception):
                observer.stop()
        raise
```

- hub 自身は**起動済みかどうかを記録せず**、追加の冪等判定も行いません；`start()` / `stop()` の重複呼び出しの安全性は各観測者の実装が保証します（`Observer.start` / `Observer.stop` の約定は冪等を要求します）。
- 配信（`on_event`）と登録（`add_observer`）は起動停止状態の影響を受けません：未起動の観測者もイベントを受信し、問題が起きるかどうかはその実装次第です。
- 組み立てエントリ（`assembly/core_run.py` の `run_local_resources` / `run_reporting_resources`）はコンテキスト進入時に `observers.start()` を呼び出し、退出時に `clock` → `tickers` → `observers` の逆順で回収します。

## 型による観測者の検索

```python
def find[O: Observer](self, observer_type: type[O]) -> O | None:
```

検索ルール：

1. まず**自層**に直接登録された観測者を走査し、最初の `isinstance` 一致者を返します（したがってサブクラスのインスタンスも一致します）；
2. 自層で見つからない場合、登録順にネストされた `ObserverHub` へ再帰的に入って検索します；
3. すべてで見つからない場合は `None` を返します。

したがって**呼び出し側に近い登録ほど優先されます**。

典型的な用途は、ノードが結果を読み取る際にライフサイクル観測者を特定することです：単独実行時は `LifecycleObserver` がノードの hub に直接登録され、グラフスケジューリング時はグラフレベルの hub に存在し、`find` は再帰的に両方をヒットします：

```python
from celestialflow.persist import LifecycleObserver

lifecycle = node.observers.find(LifecycleObserver)
db_path = lifecycle.db_path if lifecycle is not None else None
```

## 使用例

### 登録とブロードキャスト

```python
from celestialflow.observer import (
    Event,
    MetricsObserver,
    Observer,
    ObserverHub,
    TaskSuccessEvent,
)


class MyObserver(Observer):
    def on_event(self, event: Event) -> None:
        match event:
            case TaskSuccessEvent():
                print(f"{event.node} 成功: {event.result_repr}")
            case _:
                pass


hub = ObserverHub()
hub.add_observer(MyObserver())
hub.add_observer(MetricsObserver())
```

### ネストされた hub と find

```python
from celestialflow.observer import ObserverHub
from celestialflow.persist import LifecycleObserver

graph_hub = ObserverHub()
graph_hub.add_observer(LifecycleObserver())

node_hub = ObserverHub()
node_hub.add_observer(graph_hub)  # ノードはグラフレベルの観測者を共有

found = node_hub.find(LifecycleObserver)
print(found is not None)  # True、find は graph_hub へ再帰的に入る
```

## 組み立てシーン

ノードの観測者 hub は `BaseTaskNode` が保持し、通常はグラフレベルの hub がネストされています。組み立て（`assembly/core_run.py`）フェーズでは：

- `MetricsObserver` が書き込みモデルとして登録されます；
- `LifecycleObserver` / `LogObserver`（`persist` モジュール由来）が登録され、自身が `LifecycleInlet` / `LogInlet` と spout を駆動してディスクへの永続化を完了します；
- レポートを有効にすると `PushObserver`（`reporter` 由来）が登録されます；`SnapshotTicker` / `InjectionTicker` は `TickHub` に登録され、`TickClock` が駆動します。

これらはすべて `observers.add_observer(...)` で hub に接続されます。ノードは `hub.on_event(...)` にブロードキャストするだけで、具体的な観測者の詳細を認識しません。リソースの準備と回収は `hub.start()` / `hub.stop()` が統一的に駆動するため、観測者自身のファイル、接続、バックグラウンドスレッドは実行期間全体にわたって対で開閉されます。

## 注意事項

1. **スレッドセーフ**：`add_observer` は実行期に呼び出せます。読み取り側はロックなしでもスナップショットを安全にイテレーションできます。
2. **例外は逃げない**：単一の観測者の例外は hub 内に隔離され、同一バッチの他の観測者を中断せず、ノードの実行経路にも戻りません。
3. **自体も Observer**：`ObserverHub` は `Observer` を継承するため、別の hub に登録できます（それゆえ循環検出が必要です）。
4. **`find` の優先度**：まず自層、次にネスト層；同じ型の複数インスタンスがある場合は最初にヒットしたものだけを返します。
5. **起動停止の順序**：`start` は正順、`stop` は逆順；起動失敗時は起動済みの観測者を逆順にロールバックし、停止フェーズの例外は `ExceptionGroup` に集約されます。
