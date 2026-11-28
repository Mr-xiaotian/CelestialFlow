# tests/runtime/test_types.py

> 📅 最終更新日: 2026/11/26

## 役割
`celestialflow.runtime.util_types` の値オブジェクト、コンテキストマネージャ、オプションのロック付き値ラッパー、ライフサイクル状態列挙、イベント定数を検証し、それらが実行時に各種ノード/キューで正しく使用されることを確認します。

## コアテスト対象
- `TerminationSignal`: 終了センチネル。`id` と `source` を保持。
- `TerminationIdPool`: 終了信号 ID プール。
- `NoOpContext`: 空のコンテキストマネージャ。ロックの無効化に使用可能。
- `ValueWrapper`: スレッドセーフなカウンタラッパー。独自にロックを生成する、外部ロックを再利用する、あるいは `NoOpContext` を渡してロックを無効化できる。
- `NodeStatus`: ライフサイクル状態の `IntEnum`。
- `CTreeEvent`: イベント名定数の集合。現在は `task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge` を含む。

## テストカバレッジマトリクス

| テストクラス | ケース数 | カバレッジ目標 |
|--------|--------|---------|
| `TestUtilTypes` | 22 | `TerminationSignal`（3）、`TerminationIdPool`（3）、`NoOpContext`（3）、`ValueWrapper`（8）、`NodeStatus`（3）、`CTreeEvent`（2） |

### グループ別の内訳

| グループ | ケース数 | カバレッジポイント |
|------|--------|--------|
| `TerminationSignal` | 3 | デフォルトパラメータ、カスタムパラメータ、一部のキーワード引数のみ |
| `TerminationIdPool` | 3 | 非空リスト、空リストの境界、単一要素リスト |
| `NoOpContext` | 3 | `with` 文の出入り、例外の透過、`__enter__` / `__exit__` の直接呼び出し |
| `ValueWrapper` | 8 | 基本読み書き、ロック付き読み書き、ロックコンテキスト、`get_lock` が外部ロック/自前ロック/`NoOpContext` を返す、自前ロックインスタンスの独立性、負の値 |
| `NodeStatus` | 3 | 列挙値、`IntEnum` と整数の比較、メンバー数 |
| `CTreeEvent` | 2 | タスク関連定数、終了関連定数 |

## カバレッジポイント
- `TerminationSignal` / `TerminationIdPool` の構築セマンティクス。
- `NoOpContext` のコンテキスト管理動作と例外の透過伝播。
- `ValueWrapper` のロックあり、ロック再利用、ロック無効化の 3 モードにおける読み書きセマンティクス。
- `NodeStatus`、`CTreeEvent` の列挙値。

## 主要シナリオ
- `TerminationSignal` はデフォルトで `id == -1`、`source == "input"`；`_id`/`source` の部分キーワード構築をサポート。
- `ValueWrapper.get_lock()` は `Lock` を渡した場合はそのロックを返し、渡さない場合は自前で生成した実ロックを返し、明示的に `NoOpContext` を渡した場合はそのインスタンスを返す（読み書きはロックされない）。
- 各 `ValueWrapper` が自前で生成したロックは互いに独立し、インスタンス間で共有されない。
- `ValueWrapper.add()` / `get()` はロックを保持した状態で値を変更/読み取り、テストは `with v.get_lock()` で手動でロックコンテキストに入ってセマンティクスを検証します。
- `NodeStatus` は `IntEnum` で、整数と比較でき、メンバー数は 3。
- `CTreeEvent` のタスク定数は `TASK_INPUT`、`TASK_SUCCESS`、`TASK_ERROR`、`TASK_RETRY`、`TASK_SKIP` を含み、終了定数は `TERMINATION_INPUT`、`TERMINATION_MERGE` を含みます。

## 実行方法

```bash
uv run pytest tests/runtime/test_types.py -v
uv run pytest tests/runtime/test_types.py -k "value_wrapper or noop" -v
uv run pytest tests/runtime/test_types.py -k "termination" -v
```

## 注意事項
- テストコードは `tests/runtime/test_types.py` にあり、対応する実装は `src/celestialflow/runtime/util_types.py` にあります。
- `CTreeEvent` のアサーションは完全なイベント名（`TASK_RETRY == "task.retry"`）を使用し、プレフィックス定数に依存しません；`TASK_SKIP` も同じケース内でアサートされます。
- 本ファイルは同モジュールの `NodeMetrics` と `MetricsView` をカバーしていません（`NodeMetrics` は `tests/reporter/test_snapshot.py` 内で構築して使用されています）。
- `test_value_wrapper_defaults_to_real_lock` は `type(threading.Lock())` で `isinstance` 判定を行い、旧バージョンの Python で `threading.Lock` がファクトリ関数である場合にも対応します。
