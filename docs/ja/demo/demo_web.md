# demo/demo_web.py

> 📅 最終更新日: 2026/11/26

## 目標

本ファイルには 2 つのデモが含まれる：`demo_forest()`（同一の `TaskGraph` 内にある、互いに接続されていない 2 つの DAG コンポーネント）と `demo_topology_topology()`（6 層で、扇出/扇入、`TaskSplitter`、`TaskRouter` を含む複雑なタスクグラフ）。

2 つのエントリはいずれもモジュールレベルの `REPORT_URL` を読み取る。既定値は `None` で、この場合は `report=None` としてオフラインで実行する。`"http://localhost:5005"` に設定すると、`graph.run(..., report=ReportConfig(REPORT_URL))` が状態、構造、エラー、ライフサイクルのデータを celestialflow-web にプッシュする。

## デモシナリオ

### 森林（`demo_forest`）

互いに干渉しない 2 つの DAG コンポーネントが同一の `TaskGraph` 内に共存する：

```mermaid
flowchart LR
    subgraph Tree1["ツリー 1"]
        node_a["node_a"] --> node_c["node_c"]
        node_b["node_b"] --> node_d["node_d"]
        node_c --> node_e["node_e"]
        node_d --> node_e
    end
    subgraph Tree2["ツリー 2"]
        node_f["node_f"] --> node_g["node_g"]
        node_f --> node_h["node_h"]
        node_g --> node_i["node_i"]
        node_h --> node_j["node_j"]
    end
```

- ツリー 1：`node_a → node_c → node_e`、`node_b → node_d → node_e`
- ツリー 2：`node_f → node_g → node_i`、`node_f → node_h → node_j`
- すべてのノードが `add_one_sleep` を使用（`execution_mode="thread"`、`max_workers=2`）、グラフモードは `graph_mode="thread"`
- 初期タスクは `node_a`（`1..10`）、`node_b`（`11..20`）、`node_f`（`21..30`）に注入される
- 実行時は `REPORT_URL` に応じて報告の有無を決定する：`graph.run(init_tasks, report=ReportConfig(REPORT_URL) if REPORT_URL else None)`

### 複雑トポロジ（`demo_topology_topology`）

> このデモのグラフ名は `demo_web_topology` で、関数名は `demo_topology_topology`。

```mermaid
flowchart LR
    Ingest["Ingest<br/>thread | 4"] --> Normalize["Normalize<br/>thread | 4"]
    Ingest --> Validate["Validate<br/>thread | 4"]
    Normalize --> Splitter["Splitter<br/>subgraph"]
    Validate --> Splitter
    Splitter --> Router["Router<br/>rhombus"]
    Router --> StageA["StageA<br/>serial"]
    Router --> StageB["StageB<br/>thread | 3"]
    Router --> StageC["StageC<br/>thread | 3"]
    StageA --> Collect["Collect<br/>serial"]
    StageB --> Collect
    StageC --> Collect
```

ASCII 補足図：

```
Ingest ──┬── Normalize ──┐
         └── Validate ───┴── Splitter ── Router ──┬── StageA ──┐
                                                  ├── StageB ──┴── Collect
                                                  └── StageC ──┘
```

- `Ingest` → 24 個のシードタスクを注入（thread モード、4 worker）
- `Normalize` → タスク値を正規化して増幅する；`7` は 3 回連続で失敗した後 **リトライを使い果たして失敗** し、`11` は 1 回失敗した後にリトライで成功する（thread モード、4 worker、`max_retries=2`）
- `Validate` → タスクを検証する；`11` は **リトライ不可** の `RuntimeError` を直接スローする（thread モード、4 worker）
- `Splitter` → 上流から渡されたイテラブルな結果を個別のエントリに分割する（各タスクは 2〜3 個のエントリに分割される）
- `Router` → `item % 3` に従ってエントリを `StageA` / `StageB` / `StageC` に振り分ける。3 本の下流エッジの転送量はそれぞれ異なる
- `StageA`（serial）/ `StageB`、`StageC`（thread、3 worker）→ 3 つの並列処理ブランチ
- `Collect` → 3 つの stage の出力を集約する（serial）

**グラフ構造**：DAG、多層扇出/扇入 + 分割 + ルーティング
**グラフモード**：`graph_mode="thread"`、ノード内部は serial / thread 実行モードが混在

## 報告方法

報告は実行エントリで `ReportConfig` を明示的に渡すことで有効になる。フレームワークはホストプロジェクトの設定ファイルから報告設定を暗黙に読み込まない。demo はモジュールレベルの変数で報告の有無を制御する：

```python
from celestialflow import ReportConfig

# ファイル先頭
REPORT_URL: str | None = None  # "http://localhost:5005" に変更すると報告を有効化

# 2 つの demo 内部
graph.run(init_tasks, report=ReportConfig(REPORT_URL) if REPORT_URL else None)
```

- `ReportConfig` は `celestialflow` パッケージから再エクスポートされており、構築パラメータ `url` は `http` / `https` で始まるアドレスでなければならない。オブジェクトは構築時に検証を行う（不正なアドレスは `ConfigurationError` を送出）。末尾の `/` は取り除かれる。
- `REPORT_URL` が `None`（既定）の場合は `report=None` を渡し、報告しないことを意味する。2 つの demo は web サービスがない場合でも単独で実行できる。
- `url` を渡さずに `ReportConfig()` を直接構築した場合は、デフォルトアドレス `http://127.0.0.1:5005` が使用される。

`demo_topology_topology` の報告コードは `demo_forest` と完全に同じ：

```python
seeds = [*range(1, 21), 3, 5, 8, 12]
graph.run({"Ingest": seeds}, report=ReportConfig(REPORT_URL) if REPORT_URL else None)
```

## web 側で観察できる内容

| 観点 | 観察内容 |
|------|---------|
| 構造図 | 九ノードの多層トポロジ；`Splitter` は subgraph、`Router` は菱形として表示される。「エッジラベル」を有効にすると、各エッジの累計/増分転送量を観察できる |
| ノード状態カード | 各ノードの処理中/成功/失敗カウント、および異なる実行モード（serial / thread）と並行度 |
| エラーログ | `Normalize` の `ValueError`（リトライ後も失敗）と `Validate` の `RuntimeError`（リトライ不可）の 2 種類のエラー |
| プログレスバー | 成功 / 失敗 / スキップなど各セグメントの比率 |
| ライフサイクル | リトライ回数（`retry_times`）が失敗レコードとともに永続化される |

## 主要設定

- 各ノードは `TaskExecutor(..., execution_mode="thread" | "serial")` で実行モードを明示的に指定
- `normalize.set_retry_exceptions(ValueError)` でリトライ可能な例外を指定；`max_retries=2` で 2 回のリトライ機会を提供
- `Ingest` は 24 個のシードタスクを注入し、うち `3`、`5`、`8`、`12` は先行するシード値と重複する。demo は `skip_func` を設定していないため、これらの重複値は重複排除されず、通常のタスクとして各ノードに入る
- グラフモードは `graph_mode="thread"` で、ノード内部は実行モードを混在できる
- 報告はモジュールレベルの `REPORT_URL` で制御する。既定の `None` は完全なオフラインを意味する

## 主要な実装

- `make_flaky(fail_map)`：「最初の `fail_map[n]` 回は `ValueError` をスローし、その後成功する」タスク関数を構築する。リトライ可能な失敗の生成に用いる（`Normalize` は `{11: 1, 7: 3}` を使用）。
- `make_stage_task(prefix)`：`f"{prefix}({x})"` を返す stage タスク関数を構築する。
- `split_task(items)`：`sleep(0.03)` の後にイテラブルをそのまま返し、`TaskSplitter` に項目ごとの分割を委ねる。
- `route_task(item)`：`item % 3` に従って `{"StageA"|"StageB"|"StageC": item}` を返し、`TaskRouter` に振り分けを委ねる。
- `ingest_task` / `validate_task` / `collect_task`：それぞれ注入、検証、集約のステージに対応する。`validate_task` は `n % 11 == 0` のときリトライ不可の `RuntimeError` をスローする。

## 発生しうる問題

1. **アサーションなし**：デモスクリプトであり、結果の正確性は検証しない。
2. **タスク関数に sleep を含む**：各ステージの sleep は 0.02s（`route_task`）から 1s（`ingest_task`）までさまざまで、完全な実行には数十秒かかると見込まれる。
3. **報告は任意**：既定の `REPORT_URL=None` では web サービスにアクセスしない。`http://localhost:5005` に設定したが celestialflow-web を起動していない場合、報告と注入取得はいずれも失敗し、コンソールに接続エラーのトレースバックが表示される（プッシュスレッドとテンポ設定側が捕捉して出力するため、タスクの実行には影響しない）。完全にオフラインで実行したい場合は `REPORT_URL=None` のままでよい。
4. **Normalize / Validate の失敗**：`Normalize` の `7` と `Validate` の `11` が失敗パスを生み出す。スクリプト自体は起動時に外部サービスに依存せず、単独で実行できる。

## 実行方法

```bash
python demo/demo_web.py
```

`__main__` は `demo_forest()` と `demo_topology_topology()` を順に実行し、両者は独立して動作する。

> 既定ではオフラインで実行され、サービスの起動は不要。web ダッシュボードを観察したい場合は、まずファイル先頭の `REPORT_URL` を `"http://localhost:5005"` に変更し、celestialflow-web を起動する。

## 想定される動作

2 つの demo はともに**ターミナルに各ノードのカウントサマリーを出力しない**。ローカル実行時はターミナルにフレームワーク自身のログのみが現れる。`REPORT_URL` を設定し、かつ web サービスが利用できない場合は、さらに接続エラーのトレースバックも表示される。実行結果は celestialflow-web のダッシュボードで観察できる：

```
Ingest → Normalize / Validate → Splitter → Router → StageA / StageB / StageC → Collect
```

> 既定（`REPORT_URL=None`）ではスクリプトはローカル計算のみを完了し、報告データは一切生成しない。

## 依存関係

- `celestialflow`（`TaskGraph`、`TaskExecutor`、`TaskSplitter`、`TaskRouter`、`ReportConfig`）
- `demo_utils`（`add_one_sleep`）
- Python 標準ライブラリ：`time`、`typing`、`collections.abc`
- 外部サービス：celestialflow-web（`REPORT_URL` が `None` でない場合のみ必要）
