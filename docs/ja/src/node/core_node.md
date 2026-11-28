# src/celestialflow/node/core_node.py

> 📅 最終更新日: 2026/11/26

`core_node.py` は CelestialFlow ノード層のコア基底クラス `BaseTaskNode[T, R, Y]` を定義します。これは「キュー通信 / タスクスケジューリング / イベント追跡 / 観測者コールバック」などのランタイム関心を 1 つのオブジェクトに集約し、上位の `TaskExecutor` / `TaskSplitter` / `TaskRouter` が再利用するための `run` / `start` などのエントリメソッドを公開します。

> ⚠️ `BaseTaskNode` は **内部基底クラス** であり、**公共 API としてエクスポートされません**。ユーザーに見えるのは `TaskExecutor` / `TaskSplitter` / `TaskRouter` の 3 つのノードクラスのみです。

## コアオブジェクト

### `BaseTaskNode[T, R, Y]`

3 つのジェネリックパラメータはそれぞれ次を表します：入力タスク型 `T`、`func` の直接戻り値型 `R`、下流へ送信する結果型 `Y`。

| フィールド | 型 | 説明 |
|------|------|------|
| `dispatch` | `TaskDispatch[T, R, Y]` | タスクスケジューラ（内部コンポーネント）。`__init__` で作成 |
| `task_queue` | `TaskInQueue[T]` | 入力タスクキュー |
| `yield_queue` | `TaskOutQueue[Y]` | 出力結果キュー（下流ノードへ） |
| `ctree_client` | `EventClient` | イベントクライアント（ctree）、デフォルト `LocalEventClient()` |
| `observers` | `ObserverHub` | 観測者ディスパッチセンター。`add_observer()` で `Observer` を登録 |
| `tickers` | `TickHub` | ティックディスパッチセンター。`add_ticker()` で `Ticker` を登録；独立実行時はノードクロックが駆動し、グラフスケジューリング時はグラフレベル hub に収容される |
| `func` | `Callable[[T], R]` または `Callable[[T], Awaitable[R]]` | タスクを実際に実行するコールバック |
| `execution_mode` | `str` | `'serial'` / `'thread'` / `'async'`、デフォルト `'serial'` |
| `max_workers` | `int` | 最大並行 worker 数（デフォルト `min(32, cpu_count+4)`） |
| `max_retries` | `int` | 単一タスクの最大リトライ回数（`1` は「元 1 回 + リトライ 1 回」）。構築時に `max(max_retries, 0)` でクランプされ、負値は一律 `0` として扱われます |
| `retry_exceptions` | `tuple[type[Exception], ...]` | リトライ可能な例外型の集合。`set_retry_exceptions` で登録 |
| `max_queue_size` | `int` | 入力キューの容量上限（`0` は無制限） |
| `max_info` | `int` | ログ内の各タスク文字列の最大長（デフォルト `50`） |
| `skip_func` | `Callable[[T], bool] | None` | タスクスキップ判定関数。デフォルト `None` はスキップしないことを意味 |
| `_name` | `str` | ノード / マネージャ名 |

> ノードは lifecycle データベースパスのフィールドを**保持しません**。永続化された結果を読み取る必要がある場合、`_find_lifecycle_db_path()` が `self.observers.find(LifecycleObserver)` を通じて observer hub（ネストされたグラフレベルの hub も貫通可能）を再帰的に探索し、その `db_path` を取得します。

```mermaid
classDiagram
    class BaseTaskNode {
        +TaskDispatch dispatch
        +TaskInQueue task_queue
        +TaskOutQueue yield_queue
        +EventClient ctree_client
        +ObserverHub observers
        +TickHub tickers
        +Callable func
        +str execution_mode
        +int max_workers
        +int max_retries
        +int max_queue_size
        +int max_info
        +set_name(name)
        +set_execution_mode(mode)
        +set_retry_exceptions(*exceptions)
        +set_ctree(client)
        +set_skip_func(func)
        +add_observer(observer)
        +add_ticker(ticker)
        +get_tickers()
        +connect_to(next_node)
        +put_task(task)
        +put_signal()
        +drain_task_queue()
        +run(task_source, log_level, interval)
        +run_async(task_source, log_level, interval)
        +restore_db(db_path, log_level, interval)
        +start()
        +start_async()
        +get_meta()
        +get_success_pairs()
        +get_error_pairs()
        +process_task_success(envelope, result, start_perf)*
    }
```

> 注：ノードは `TaskMetrics` を**保持しなくなりました**。カウントと統計は `MetricsObserver` がイベントに基づいて維持します（単独実行時はグラフ / ノード組み立てエントリで登録、下記参照）。`BaseTaskNode` 自身は `observers` を通じてイベントをブロードキャストするだけです。

## 初期化

```python
def __init__(
    self,
    name: str,
    func: Callable[[T], R] | Callable[[T], Awaitable[R]],
    *,
    execution_mode: str = "serial",
    max_workers: int | None = None,
    max_retries: int = 1,
    max_queue_size: int = 0,
    max_info: int = 50,
    skip_func: Callable[[T], bool] | None = None,
): ...
```

`__init__` の主要動作:

1. `set_name` で名前を書き込み、`_set_func` でコールバックシグネチャを検証（位置引数を 1 つだけ受け取る必要がある）。それ以外は `ConfigurationError` を送出；
2. `set_skip_func` でタスクスキップ判定関数を登録（同様に単一位置引数が必要）。`None` はスキップしない；
3. `set_execution_mode` がモードの正当性を検証；`execution_mode == "async"` だが `func` が `iscoroutinefunction` でない場合は `ConfigurationError` を送出；
4. `max_workers / max_retries / max_queue_size / max_info` を初期化：`max_workers` の省略時は `min(32, (os.cpu_count() or 1) + 4)`；`max_retries` は `max(max_retries, 0)` でクランプされ、負値は `0` として扱われます；その後 `retry_exceptions` を空タプルにプリセット；
5. デフォルトで `LocalEventClient()` をインストール。後で `set_ctree(...)` で置換可能；
6. `TaskDispatch(cast(BaseTaskNode[T, R, Y], self), self.func, self.max_workers)` をインスタンス化し、`TaskInQueue`（`out_name` はノード名）/ `TaskOutQueue`（`in_name` はノード名）/ `ObserverHub` / `TickHub` を新規作成；
7. lifecycle パスのフィールドは一切設定しません：永続化観測者は `run_local_resources`（単独実行）またはグラフレベルの観測者（グラフスケジューリング）が `observers` に登録し、結果の読み取り時に `observers.find(...)` で位置を特定します。

## 設定 setter と登録メソッド

| メソッド | 役割 | エラー |
|------|------|------|
| `set_name(name)` | ノード / マネージャ名を設定 | — |
| `set_execution_mode(execution_mode)` | `'serial'` / `'thread'` / `'async'` を切り替え | `InvalidOptionError`（モード不正）、`ConfigurationError`（`async` だが `func` がコルーチンでない） |
| `set_ctree(ctree_client)` | イベントクライアントを置き換え | — |
| `set_retry_exceptions(*exceptions)` | `retry_exceptions` にリトライ可能な例外型を追加 | — |
| `set_skip_func(skip_func)` | タスクスキップ判定関数を設定 | `ConfigurationError`（引数数 ≠ 1）、`CallableParameterKindError`（VAR/KEYWORD 引数を含む） |
| `add_observer(observer)` | `Observer` を `ObserverHub` に登録 | — |
| `add_ticker(ticker)` | ノードレベルの `Ticker` を `TickHub` に登録 | — |
| `_set_func(func)` | `func` を書き込んで検証 | `ConfigurationError`（引数数 ≠ 1）、`CallableParameterKindError`（VAR/KEYWORD 引数を含む） |

> すべての setter は `start()` / `start_async()` の前に呼び出す必要があり、**`start` 後の再変更は有効であるとは保証されません**。

## テンプレートメソッドとクエリ

`BaseTaskNode` は `TaskExecutor` / `TaskSplitter` / `TaskRouter` がオーバーライドするための **抽象フック** を 1 つだけ公開します:

| メソッド | 役割 |
|------|------|
| `process_task_success(task_envelope, result, start_perf) -> None` | worker が結果を正常に取得した際、ノードは「イベントブロードキャスト + 下流配信」などの操作を行う必要がある；新規の `BaseTaskNode` は直接 `NotImplementedError` を送出 |

補助クエリメソッド:

- `get_name() -> str`：ノード名を返します。
- `get_tickers() -> TickHub`：ノード自身のティック hub を返します。外部からの ticker 登録や照会に使用できます。
- `_get_class_name() -> str`：現在のノードクラス名を返します。
- `get_meta() -> dict[str, Any]`：構築期メタ情報 `{"class_name", "execution_mode", "max_workers"}` を返します。グラフ構造とともに一度だけ報告されます。
- `get_retry_error_type_names() -> set[str]`：`retry_exceptions` 内の各クラスの `__name__` 集合を返します。`restore_db` がエラータイプでフィルタリングするために使用します。
- `get_success_pairs() -> list[tuple[T, R]]`：`_find_lifecycle_db_path()` で lifecycle ライブラリを特定し、成功した `(task, result)` レコードを読み取ります。**単独実行でもグラフスケジューリング下でも使用可能**；`LifecycleObserver` が見つからない（またはその `db_path` がまだ準備できていない）場合のみ空リストを返します。
- `get_error_pairs() -> list[tuple[T, PersistedError]]`：同様に lifecycle ライブラリから失敗レコードを読み取り、`PersistedError` でラップします。使用可能条件は `get_success_pairs()` と同じです。

> 実行期状態は `MetricsObserver` のスナップショットビュー（`MetricsView.get_node_metrics()`）が提供し、lifecycle ライブラリのパスは観測者 hub の再帰探索（`_find_lifecycle_db_path()`）で取得します。

## 下流のバインド

`connect_to(next_node)` は現在のノードから下流への伝送接続を確立します:

```python
def connect_to(self, next_node: BaseTaskNode[Any, Any, Any]) -> None:
    self.yield_queue.add_queue(next_node.get_name(), next_node.task_queue)
    next_node.task_queue.add_source_name(self.get_name())
```

バインドはノードとキューの間のデータパスのみを確立します。上流・下流の伝送カウントは**カウンタオブジェクトを共有せず**、`MetricsObserver` が `TaskInputEvent` を受信したときに導出します（上流の配信は受信側の上流カウントと発信元側の下流カウントの両方に加算）。したがって `connect_to` はバインドのみを行い、カウンティングには参加しません。

## タスク注入

| メソッド | 動作 |
|------|------|
| `put_task(task)` | 単一タスクを `TaskEnvelope(task, input_id)` にラップします。`input_id` は `ctree_client.emit(CTreeEvent.TASK_INPUT)` で生成；その後エンキューして `TaskInputEvent` をブロードキャスト（`parent_ids=()`、`from_node=None`、外部からの直接注入を意味） |
| `put_signal()` | `ctree_client.emit(CTreeEvent.TERMINATION_INPUT)` で `termination_id` を生成し、`TerminationSignal(termination_id, source="input")` をキューに配置して `TerminationInputEvent` をブロードキャスト |
| `drain_task_queue()` | タスクキューを空にし、残存する各タスクを `UnconsumedError()` として `handle_task_fail` 経由で処理 |

## エントリメソッド

### `run(task_source, *, if_put_signal=True, log_level=DEFAULT_LOG_LEVEL, interval=DEFAULT_TICK_INTERVAL)`

```python
def run(
    self,
    task_source: Iterable[T],
    *,
    if_put_signal: bool = True,
    log_level: str = DEFAULT_LOG_LEVEL,
    interval: float = DEFAULT_TICK_INTERVAL,
) -> None:
    error_list: list[Exception] = []
    try:
        with run_local_resources(
            self.observers,
            self.tickers,
            log_level=log_level,
            interval=interval,
        ):
            for task in task_source:
                self.put_task(task)
            if if_put_signal:
                self.put_signal()
            self.start()
    except Exception as exception:
        error_list.append(exception)
    if error_list:
        raise ExceptionGroup("Errors occurred during run", error_list)
```

パラメータ：

| パラメータ | 型 | デフォルト値 | 説明 |
|------|------|--------|------|
| `task_source` | `Iterable[T]` | 必須 | 注入するタスクソース |
| `if_put_signal` | `bool` | `True` | タスク注入後に自動で `put_signal()` するかどうか |
| `log_level` | `str` | `DEFAULT_LOG_LEVEL`（`"INFO"`） | `LogObserver` のログフィルタレベル。そのまま `run_local_resources` へ透過 |
| `interval` | `float` | `DEFAULT_TICK_INTERVAL`（`1.0` 秒） | ティッククロックの基準周期。`run_local_resources` がノードの `tickers` を駆動するクロック間隔として使用 |

`run_local_resources`（`celestialflow.assembly` に配置）は単一ノードの実行期リソースの組み立てを担当します：`MetricsObserver` を作成して登録し、`LifecycleObserver` / `LogObserver` を組み立て（それぞれが spout を保持し、起動・停止します）、`TickClock(interval, self.tickers)` でノード自身のティック hub を駆動します。このコンテキストマネージャは `None` のみを生成し、lifecycle データベースパスを返しません——`get_success_pairs()` / `get_error_pairs()` が必要時に `observers.find(LifecycleObserver)` で取得し直します。`log_level` は `normalize_log_level` で正規化され（大文字小文字と前後の空白を無視）、不正なレベルは `InvalidOptionError`、文字列以外は `ConfigurationError` を送出します。

### `async run_async(task_source, *, if_put_signal=True, log_level=DEFAULT_LOG_LEVEL, interval=DEFAULT_TICK_INTERVAL)`

非同期バージョン。パラメータの意味は `run` と完全に同じです（`log_level` / `interval` の透過を含む）。違いは最後に `await self.start_async()` を呼び出すことで、同様に `run_local_resources(self.observers, self.tickers, log_level=log_level, interval=interval)` コンテキスト内で実行されます。

### `restore_db(db_path, statuses=None, *, filter_by_error_type=False, log_level=DEFAULT_LOG_LEVEL, interval=DEFAULT_TICK_INTERVAL)`

sqlite データベースから前回の未完了タスクを読み込み、リプレイします:

1. `statuses` のデフォルトは `["failed", "pending"]`；
2. `load_tasks_grouped_by_node(db_path, statuses)` でノード名ごとにレコードを取り出します；
3. `filter_by_error_type=True` の場合、`get_retry_error_type_names()` で `error_type` をフィルタリング（`pending` レコードは常に保持）；
4. `record["task_json"]` を取り出した後、`self.run(tasks, log_level=log_level, interval=interval)` を呼び出します。つまり `log_level` / `interval` は単独実行エントリへ引き続き透過されます。

### `start()`

- 準備フェーズ `_prepare_start` で `observers.on_event(NodeStartEvent(...))` を通じて起動イベントをブロードキャスト（`execution_mode` / `max_workers` / `start_time=time.time()` を含む）；
- `execution_mode` に応じて `dispatch.dispatch_serial()` / `dispatch.dispatch_thread()` を選択；`async` は `start_async` へ、それ以外は `InvalidOptionError` を送出；
- 終了フェーズ `_finish_start` で `observers.on_event(NodeEndEvent(...))` を通じて終了イベントをブロードキャスト（`elapsed` と `end_time=time.time()` を含む）；
- いずれのフェーズで発生した例外も最終的に `ExceptionGroup("Errors occurred during execution", ...)` に集約されて送出。

### `async start_async()`

- `execution_mode == "async"` の場合のみ正当。それ以外は `InvalidOptionError` を送出；
- 内部で `await self.dispatch.dispatch_async()` を呼び出し、終了時に同様に `observers.on_event(NodeEndEvent(...))` をブロードキャスト（`end_time` を伴う）。

## 結果 / イベント / エラー処理

| メソッド | 役割 |
|------|------|
| `process_task_success(envelope, result, start_perf)` | 抽象フック。成功処理はサブクラスが実装 |
| `handle_task_fail(envelope, exception)` | `ctree_client.emit(CTreeEvent.TASK_ERROR, parents=[task_id])` で `error_id` を生成し、`observers.on_event(TaskFailEvent(...))` をブロードキャスト |
| `handle_task_skip(envelope)` | `ctree_client.emit(CTreeEvent.TASK_SKIP, parents=[task_id])` で `skip_id` を生成し、`observers.on_event(TaskSkipEvent(...))` をブロードキャスト |
| `log_task_retry(envelope, exception, fail_times)` | `ctree_client.emit(CTreeEvent.TASK_RETRY, parents=[task_id])` で `retry_id` を生成し、`observers.on_event(TaskRetryEvent(...))` をブロードキャスト（`retry_times` と `retry_id` を含む）；lifecycle 状態の更新は `LifecycleObserver` がイベントに応答して実施 |
| `_get_repr(task) -> str` | `format_repr(task, self.max_info)` で可読な文字列を生成 |
| `_find_lifecycle_db_path() -> Path | None` | `observers.find(LifecycleObserver)` を通じて再帰的に探索し、その `db_path` を返します；見つからない場合は `None` |

## 主要なデータフロー

```mermaid
flowchart LR
    subgraph "BaseTaskNode"
        PutTask[put_task] -->|envelope| TaskQueue[TaskInQueue]
        PutSignal[put_signal] -->|signal| TaskQueue
        TaskQueue --> Dispatch[TaskDispatch]
        Dispatch -->|serial / thread / async| Worker[worker / async_worker]
        Worker -->|on success| PTS[process_task_success]
        Worker -->|on fail| HTF[handle_task_fail]
        Worker -->|on retry| LTR[log_task_retry]
        PTS --> YieldQueue[TaskOutQueue]
        YieldQueue --> Downstream[(下流ノード)]
        PTS -->|TaskSuccessEvent| Hub[ObserverHub]
        HTF -->|TaskFailEvent| Hub
        LTR -->|TaskRetryEvent| Hub
    end

    PutTask --> CT[ctree_client]
    HTF --> CT
    PTS --> CT

    Hub --> Metrics[MetricsObserver]
    Hub --> Lifecycle[LifecycleObserver]
    Hub --> Log[LogObserver]
    Lifecycle --> SQLite[(sqlite 永続化)]
    Log --> LogStore[(ログファイル)]
```

`ObserverHub` はノードイベントブロードキャストの出口側です：ノードはイベント発生時に `self.observers.on_event(SomeEvent(...))` を統一的に呼び出し、登録済みの `MetricsObserver` / `LifecycleObserver` / `LogObserver` などがそれぞれそれに応じてカウント更新、データベース書き込み、ログ出力を行います。これらの観測者は `run_local_resources`（単独実行）またはグラフレベルクライアントの組み立てによって注入されます；グラフスケジューリング時にはノードの hub にグラフレベルの hub がネストされるため、`observers.find(...)` は貫通して探索できます。

## 使用例

> `BaseTaskNode` は直接外部に公開されません。以下の例はカスタムノードを実装するために継承する方法を示します；実際のプロダクションでは `TaskExecutor` の継承を推奨します。

```python
from celestialflow.node.core_node import BaseTaskNode
from celestialflow.runtime import TaskEnvelope
from celestialflow.runtime.util_types import CTreeEvent
from celestialflow.observer import TaskSuccessEvent, TaskInputEvent


class SquareNode(BaseTaskNode[int, int, int]):
    """整数を二乗する最小ノードの例。"""

    def process_task_success(self, task_envelope, result, start_perf):
        task = task_envelope.get_task()
        task_id = task_envelope.get_id()

        result_id = self.ctree_client.emit(CTreeEvent.TASK_SUCCESS, parents=[task_id])
        self.observers.on_event(
            TaskSuccessEvent(
                node=self.get_name(),
                task=task,
                task_repr=str(task),
                result=result,
                result_repr=str(result),
                elapsed=0.0,
                task_id=task_id,
                success_id=result_id,
            )
        )

        for target in self.yield_queue.get_target_names():
            downstream_id = self.ctree_client.emit(
                CTreeEvent.TASK_INPUT, parents=[result_id]
            )
            self.observers.on_event(
                TaskInputEvent(
                    node=target,
                    task=result,
                    task_repr=str(result),
                    input_id=downstream_id,
                    parent_ids=(result_id,),
                    from_node=self.get_name(),
                )
            )
            self.yield_queue.put_target(
                target, TaskEnvelope(task=result, id=downstream_id)
            )


node = SquareNode("Square", lambda x: x * x, execution_mode="serial")
node.run([1, 2, 3, 4])
```

## 例外一覧

| 例外 | トリガーシーン |
|------|---------|
| `ConfigurationError` | `_set_func` / `set_skip_func` の引数数 ≠ 1；`set_execution_mode("async")` だが `func` がコルーチンでない；`log_level` が文字列でない；`interval` が正数でない（`TickClock` の検証による） |
| `InvalidOptionError` | `execution_mode` が `("serial", "thread", "async")` のいずれにも該当しない；`start()` 時にモードが serial でも thread でもない；`run` / `run_async` / `restore_db` の `log_level` が許可されたレベルの集合に含まれない |
| `CallableParameterKindError` | コールバックが `POSITIONAL_ONLY` / `POSITIONAL_OR_KEYWORD` 以外の引数を含む |
| `NotImplementedError` | サブクラスが `process_task_success` をオーバーライドしていない |
| `ExceptionGroup` | `run` / `run_async` / `start` / `start_async` プロセス中の例外が最終的に集約されて送出 |

## 注意事項

1. **ワンタイム `start`**：`start()` / `start_async()` はワンタイム呼び出しです。**実行完了後にインスタンスを安全にリセットして再利用できることは保証されません**；繰り返し実行する場合は新しいノードを作成してください。
2. **setter の呼び出しタイミング**：すべての setter は `start` 前に完了させる必要があり、実行期間中に `func` を置き換えないでください。
3. **実行時リソースは組み立てエントリが管理**：`MetricsObserver` / `LifecycleObserver` / `LogObserver` は `run_local_resources`（単独実行）またはグラフレベルクライアントが組み立て、`BaseTaskNode` 自身は spout / inlet を直接保持しません；`get_success_pairs()` / `get_error_pairs()` はグラフスケジューリング下でも同様に使用できます。
4. **ctree クライアント**：デフォルトの `LocalEventClient()` は内部でイベント ID をインクリメントします。`set_ctree(...)` でいつでも `celestialtree` に接続するクライアントに置き換えることができます。
5. **ティックリソース**：ノードは独立した `tickers` hub を保持します；`run` / `run_async` は `interval` でそれを駆動し、グラフスケジューリングに参加する際はグラフレベルの組み立てがこの hub をグラフレベル hub に収容し、グラフレベルクロックが統一的に駆動します。
6. **指標と状態の照会**：ノード層は `TaskMetrics` を持たず、カウント統計は `MetricsObserver` がイベントに基づいて一元的に維持し、実行期状態は `MetricsView.get_node_metrics()` で読み取ります。
