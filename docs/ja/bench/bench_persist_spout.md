# bench/bench_persist_spout.py

> 📅 最終更新日: 2026/11/26

## 目標

永続化関連の `spout` が「キューに大量のレコードを事前投入し、バックグラウンド消費と書き込みのみを測定する」シナリオにおけるスループット上限を評価します。

本スクリプトは現在 2 種類のターゲットをカバーしています：

- `LogSpout`
- `LifecycleSpout`

ここで：

- `LogSpout` はシングルスレッドでのログファイル書き込みによるキュー消化速度を測定します
- `LifecycleSpout` は「各有効変更後に直接 `commit()`」モードでの SQLite ライフサイクルレコードのトランザクションスループットを測定します

## テスト内容

| テスト項目 | 説明 | 計測範囲 |
|--------|------|----------|
| `LogSpout` | `LogRecord` dataclass を事前構築してキューに投入し、その後 `spout` を起動してキューを空にする | `start()` から `stop()` まで |
| `LifecycleSpout` | `InsertRecord` dataclass を事前構築してキューに投入し、その後 `spout` を起動してキューを空にする | `start()` から `stop()` まで |

スクリプトが採用するモデルは：

```text
preload queue -> start spout -> drain all queued records
```

したがって、テスト結果は「バックグラウンド書き込み側の限界処理速度」により近く、呼び出し側がリアルタイムでデータを生成するコストは含まれず、`LogObserver` / `LifecycleObserver` によるイベント変換や `LogInlet` / `LifecycleInlet.send()` によるエンキューコストも含まれない。

```mermaid
flowchart LR
    Event["Event<br/>on_event"] --> Obs["LifecycleObserver / LogObserver"]
    Obs -->|"send(record)"| Inlet["LifecycleInlet / LogInlet<br/>BaseInlet のみ継承"]
    Inlet --> Queue["queue.Queue"]
    Queue --> Spout["LifecycleSpout / LogSpout"]

    Bench["本 benchmark<br/>dataclass を直接構築"] -.->|"最初の 3 段を迂回"| Queue
```

実際の実行チェーンでは、オブザーバーがイベントを消費し、レコードを構築して Inlet 経由でエンキューする。本スクリプトはレコードを直接
`spout.get_queue()` に投入し、キュー + spout の区間のみを残している。

## 主要設定

- `--log-count`: デフォルト `200_000`
- `--lifecycle-count`: デフォルト `20_000`
- `LogSpout` は一時ディレクトリ下の `bench_task_logger.log` に出力
- `LifecycleSpout` は一時ディレクトリ下の `bench_lifecycle.sqlite3` に出力
- 2 つの spout はそれぞれ `BenchLogSpout` / `BenchLifecycleSpout` サブクラスがソース内の `LogSpout` / `LifecycleSpout` を継承し、`_before_start()` をオーバーライドして出力パスを一時ディレクトリに向ける：`BenchLogSpout` はテキストファイルのハンドルを開き、`BenchLifecycleSpout` は `connect_db()` で SQLite 接続を確立する
- 一時ディレクトリは `tempfile.TemporaryDirectory()`（プレフィックス `cf_bench_log_` / `cf_bench_lifecycle_`）で作成され、`with` ブロックを抜けると自動的にクリーンアップされる
- `LifecycleSpout` は現在のプロジェクト実装、すなわち「各有効変更後に直接 `commit()`」を使用
- レコードモデルはすべて frozen dataclass に変更済み：`build_log_records()` は `LogRecord(timestamp, level, message)` を、`build_lifecycle_insert_records()` は `InsertRecord(input_event_id=..., ts=..., node=..., task=...)` を生成する。スクリプトは dataclass インスタンスを直接 `spout.get_queue()` に投入し、オブザーバーや Inlet を経由しない
- `InsertRecord` の `parent_ids` はデフォルト値 `()` を使用する。血縁付きの入力を模擬する場合は、親イベント ID のタプルを明示的に渡せる

## 出力指標

`run_spout_bench()` は 4 つの指標を返し、出力する：

| 指標 | 意味 |
|------|------|
| `records` | 今回書き込んだレコード数 |
| `elapsed` | `spout.start()` → `spout.stop()` の総所要時間（秒） |
| `throughput` | `len(records) / elapsed`、単位は records/s |
| `avg per record` | `elapsed / len(records) × 1e6`、単位はマイクロ秒/件。レコード集合が空の場合は `0.0` |

## 発生しうる問題

1. **`LogSpout` の結果は実際のハードディスク強制フラッシュ頻度とは等しくない**: 現在のテストでは各レコードに対して明示的な `flush()` や `fsync()` を実行しておらず、測定結果はファイルバッファとページキャッシュの書き込み速度により近くなります。
2. **`LifecycleSpout` のボトルネックは主にトランザクションコミットにある**: 今回の結果は、現在のディスクとトランザクションモードにおける SQLite の `commit()` スループットを大きく反映しており、Python のループオーバーヘッドだけではありません。
3. **起動・停止コストが少量サンプルの結果に影響を与える**: レコード数が少なすぎる場合、スレッド起動、停止シグナル、最終 `commit()` の固定コストが増幅されます。
4. **大規模サンプルでは不安定現象が発生する可能性がある**: ローカルでより大規模なサンプル `--log-count 500000 --lifecycle-count 50000` を試したところ、`LogSpout` は正常に完了しましたが、`LifecycleSpout` フェーズでインタープリタークラッシュが 1 回発生しました。そのため、この規模はストレス探索値と見なし、安定したベースラインとはしないことを推奨します。

## ベンチマーク結果（実測）

> 🟢 本セクションの各表の所要時間/スループットはすべて過去の実測データであり、ソースコードからは検証できないため、手動での確認が必要である。
>
> 過去のデータはレコードがまだ `dict` であったバージョンで収集されたものである。現在は frozen dataclass に変更されており、spout の消費ホットパスはほぼ同一だが、
> 正確なベースラインが必要な場合はローカルで再実行することを推奨する。

### 2026/06/17 - Windows ローカル初回実測

> 環境: Windows, ローカル `.venv`, モデルは「キュー事前投入後に spout 起動で消化」, `log-count=200000`, `lifecycle-count=20000`

| テスト項目 | レコード数 | 総所要時間 | スループット | 1 件あたり平均所要時間 |
|--------|--------|--------|------|--------------|
| `LogSpout` | 200,000 | 0.2036s | 982,287.88 records/s | 1.02 us |
| `LifecycleSpout` | 20,000 | 3.2515s | 6,151.08 records/s | 162.57 us |

**今回の結論**:

- `LogSpout` は毎秒約 100 万件に迫り、現在の実装ではログ書き込みのボトルネックは主に Python 側にはないことを示しています
- `LifecycleSpout` は毎秒約 6.1k 件で、SQLite の単一トランザクションコミット制限が明らかに影響しています
- 両者のスループット差は約 **160x**

### 2026/06/17 - Windows ローカル再テスト（中程度拡大サンプル）

> 環境: Windows, ローカル `.venv`, モデル同上, `log-count=300000`, `lifecycle-count=30000`

| テスト項目 | レコード数 | 総所要時間 | スループット | 1 件あたり平均所要時間 |
|--------|--------|--------|------|--------------|
| `LogSpout` | 300,000 | 0.2960s | 1,013,446.75 records/s | 0.99 us |
| `LifecycleSpout` | 30,000 | 4.6633s | 6,433.23 records/s | 155.44 us |

**今回の補足結論**:

- `LogSpout` はサンプル拡大後も約 **100 万件/秒** で安定
- `LifecycleSpout` はサンプル拡大後も約 **6.4k 件/秒** で安定
- 現在のマシンと実装において、`log` はボトルネックではなく、`lifecycle/sqlite` が主要な制限項目です

## 実行方法

```bash
python bench/bench_persist_spout.py
```

スクリプトの冒頭で `<プロジェクトルート>/src` を `sys.path` に挿入するため、プロジェクトをインポート可能なパッケージとしてインストールする必要はありません。ローカル仮想環境のインタープリターで直接実行することもできます：

```bash
.\.venv\Scripts\python.exe bench/bench_persist_spout.py
```

## パラメータ調整

### ログサンプル数の調整

```bash
python bench/bench_persist_spout.py --log-count 500000
```

### lifecycle サンプル数の調整

```bash
python bench/bench_persist_spout.py --lifecycle-count 50000
```

### 両方のサンプルを同時に調整

```bash
python bench/bench_persist_spout.py --log-count 300000 --lifecycle-count 30000
```

## 依存

- Python 標準ライブラリ（`argparse`、`tempfile`、`time`、`pathlib`）
- プロジェクトソースコード内の `celestialflow.persist`（パッケージルートが公開する `InsertRecord`、`LifecycleSpout`、`LogRecord`、`LogSpout`）と `celestialflow.persist.util_sqlite.connect_db`