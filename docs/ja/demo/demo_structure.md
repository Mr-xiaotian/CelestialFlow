# demo/demo_structure.py

> 📅 最終更新日: 2026/11/26

## 目標

`core_structure.py` であらかじめ定義された複数のグラフ構造（DAG と循環グラフ）をデモし、CelestialFlow におけるチェーン、クロス、グリッド、ループ、ホイール、完全グラフなど多様なトポロジーでの構築と実行方法を示す。

> フォレスト（2 つの独立したツリー状 DAG）のサンプルは [demo_web.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/demo/demo_web.md) の `demo_forest()` にあり、本ファイルには含まれない。

## デモ構造

### DAG（有向非巡回グラフ）

| 関数 | 構造 | 説明 |
|------|------|------|
| `demo_chain` | TaskChain | 5 ノード線形チェーン（`NodeA`~`NodeE`）、各ノードは `execution_mode="serial"` |
| `demo_cross` | TaskCross | 3 層クロス構造（3→1→3） |
| `demo_network` | TaskCross | 多層多分岐ネットワーク（2→3→1） |
| `demo_star` | TaskCross | 中心ノードが複数のエッジノードを指す |
| `demo_fanin` | TaskCross | 複数のソースノードが 1 つのマージノードに合流 |
| `demo_grid` | TaskGrid | 4×4 スレッドグリッド |

#### Chain（チェーン）— `demo_chain`

```mermaid
flowchart LR
    A["NodeA<br/>square"] --> B["NodeB<br/>square"]
    B --> C["NodeC<br/>square"]
    C --> D["NodeD<br/>square"]
    D --> E["NodeE<br/>square"]
```

線形 5 ノードチェーン。データは `NodeA → NodeB → NodeC → NodeD → NodeE` の順に流れ、各ノードは二乗演算（`square`、1 秒の sleep を含む）を実行する。`TaskChain` で構築され、`chain.run({"NodeA": list(range(20))})` で起動する。この呼び出しは既定の `if_put_signal=True` を使用するため、実行終了時に自動で終了シグナルが注入される。

#### Cross（クロス）— `demo_cross`

```mermaid
flowchart LR
    subgraph Layer1["第一層"]
        A["NodeA"]
        B["NodeB"]
        C["NodeC"]
    end
    subgraph Layer2["第二層"]
        D["NodeD"]
    end
    subgraph Layer3["第三層"]
        E["NodeE"]
        F["NodeF"]
        G["NodeG"]
    end

    A --> D
    B --> D
    C --> D
    D --> E
    D --> F
    D --> G
```

3 層クロス構造（3→1→3）。`TaskCross` で構築され、`cross.run(...)` で起動する。各ノードは `add_one_sleep` を使用し、うち `NodeD` の `max_workers=5`、残りは 2。

#### Network（ネットワーク）— `demo_network`

```mermaid
flowchart LR
    subgraph Input["入力層"]
        A1["A1"]
        A2["A2"]
    end
    subgraph Hidden["隠れ層"]
        B1["B1"]
        B2["B2"]
        B3["B3"]
    end
    subgraph Output["出力層"]
        C["C"]
    end

    A1 --> B1
    A1 --> B2
    A1 --> B3
    A2 --> B1
    A2 --> B2
    A2 --> B3
    B1 --> C
    B2 --> C
    B3 --> C
```

多層多分岐ネットワークトポロジー（2→3→1）で、ニューラルネットワークのフォワード伝播構造をシミュレートする。すべてのノードは `add_one_sleep` を使用する。

#### Star（スター）— `demo_star`

```mermaid
flowchart LR
    Core["Core<br/>square"] --> Side1["Side1<br/>add_5"]
    Core --> Side2["Side2<br/>add_10"]
    Core --> Side3["Side3<br/>add_15"]
```

中心ノード `Core`（`square`）が計算結果を複数のエッジノード（`add_5` / `add_10` / `add_15`）に配信し、各エッジノードが独立して処理する。

#### Fan-In（ファンイン）— `demo_fanin`

```mermaid
flowchart LR
    Source1["Source1<br/>add_5"] --> Merge["Merge<br/>add_one_sleep"]
    Source2["Source2<br/>add_10"] --> Merge
    Source3["Source3<br/>square"] --> Merge
```

複数のソースノード `Source1`、`Source2`、`Source3` の計算結果が 1 つのマージノード `Merge` に合流する。

#### Grid（グリッド）— `demo_grid`

```mermaid
flowchart TD
    Grid00["Grid00"] --> Grid01["Grid01"]
    Grid00 --> Grid10["Grid10"]
    Grid01 --> Grid02["Grid02"]
    Grid01 --> Grid11["Grid11"]
    Grid10 --> Grid11["Grid11"]
    Grid10 --> Grid20["Grid20"]
    Grid02 --> Grid03["Grid03"]
    Grid02 --> Grid12["Grid12"]
    Grid11 --> Grid12["Grid12"]
    Grid11 --> Grid21["Grid21"]
    Grid20 --> Grid21["Grid21"]
    Grid20 --> Grid30["Grid30"]
    Grid03 --> Grid13["Grid13"]
    Grid12 --> Grid13["Grid13"]
    Grid12 --> Grid22["Grid22"]
    Grid21 --> Grid22["Grid22"]
    Grid21 --> Grid31["Grid31"]
    Grid30 --> Grid31["Grid31"]
    Grid13 --> Grid23["Grid23"]
    Grid22 --> Grid23["Grid23"]
    Grid22 --> Grid32["Grid32"]
    Grid31 --> Grid32["Grid32"]
    Grid23 --> Grid33["Grid33"]
    Grid32 --> Grid33["Grid33"]
```

4×4 グリッドトポロジー。データは左上 `Grid00` から注入され、右下 `Grid33` へ層ごとに伝播する。

### 循環グラフ

| 関数 | 構造 | 説明 |
|------|------|------|
| `demo_loop` | TaskLoop | 3 ノード閉ループ、自己ロック構造 |
| `demo_wheel` | TaskWheel | 中心ノード + 4 つのループノード |
| `demo_complete` | TaskComplete | 3 ノード完全グラフ、全ペア接続 |
| `demo_multi_cycle` | TaskGraph | 多環相互接続グラフ：3 組の 2 ノード循環（A/B/C）、A2 から B1 と C1 に出力 |

#### Loop（ループ）— `demo_loop`

```mermaid
flowchart TD
    A["NodeA<br/>sleep_1"] --> B["NodeB<br/>sleep_1"]
    B --> C["NodeC<br/>sleep_1"]
    C -.->|ループバック| A
```

3 ノード閉ループ自己ロック構造。`TaskLoop` で構築。いずれのノードも `sleep_1` を使用して入力をそのまま返し、タスクが入ると A → B → C → A の間を継続的に循環し、外部から終了されるまで続く。

#### Wheel（ホイール）— `demo_wheel`

```mermaid
flowchart TD
    Core["Core<br/>sleep_1"] --> Side1["Side1<br/>sleep_1"]
    Core --> Side2["Side2<br/>sleep_1"]
    Core --> Side3["Side3<br/>sleep_1"]
    Core --> Side4["Side4<br/>sleep_1"]
    Side1 -.->|ループバック| Core
    Side2 -.->|ループバック| Core
    Side3 -.->|ループバック| Core
    Side4 -.->|ループバック| Core
```

ホイールトポロジー：中心 `Core` がタスクを 4 つのループノードに配信し、ループノードが処理完了後に `Core` にループバックし、継続的にローテーションする。`TaskWheel` で構築。

#### Complete（完全グラフ）— `demo_complete`

```mermaid
flowchart TD
    N1["Node1<br/>sleep_1"] <--> N2["Node2<br/>sleep_1"]
    N1 <--> N3["Node3<br/>sleep_1"]
    N2 <--> N3
```

3 ノード完全グラフ。すべてのノードが相互に接続されている。`TaskComplete` で構築され、いずれのノードも `sleep_1` を使用し、データは全接続トポロジー内を流れ続ける。

#### Multi-Cycle（多環相互接続）— `demo_multi_cycle`

```mermaid
flowchart TD
    subgraph CycleA["循環 A"]
        A1["A1"] --> A2["A2"]
        A2 -.->|ループバック| A1
    end

    subgraph CycleB["循環 B"]
        B1["B1"] --> B2["B2"]
        B2 -.->|ループバック| B1
    end

    subgraph CycleC["循環 C"]
        C1["C1"] --> C2["C2"]
        C2 -.->|ループバック| C1
    end

    A2 --> B1
    A2 --> C1
```

3 組の 2 ノード循環（A/B/C）。`A2` が `B1` と `C1` に出力し、多環相互接続を実現する。汎用 `TaskGraph` + `set_nodes` / `connect` で手動組み立てする。

## 主要設定

- DAG 構造：`demo_chain` の `TaskChain` は `graph_mode` を明示的に渡さず、その 5 つのノードはすべて `execution_mode="serial"` を使用する。`demo_cross` / `demo_network` / `demo_star` / `demo_fanin` / `demo_grid` のノードはほとんどが `execution_mode="thread"`
- `demo_grid`：`TaskGrid` はデフォルトの `graph_mode="thread"` を使用する（ソースコードでは `graph_mode` を明示的に渡していない）
- 循環グラフ：`demo_loop` / `demo_wheel` / `demo_complete` / `demo_multi_cycle` はいずれも明示的に `if_put_signal=False` を渡す（つまり自動終了シグナルを注入しない）。`demo_chain` は既定の `if_put_signal=True` を使用する
- ソースコードは `set_ctree()` を呼び出しておらず、`celestialtree` にも依存しない。イベントは既定で `LocalEventClient` を通る
- `demo_network`、`demo_star`、`demo_fanin`、`demo_wheel` は定義済みだが、`__main__` からは呼び出されない

## 発生しうる問題

1. **実行時間が長い**：`demo_chain`（20 タスク × 5 ノード、`execution_mode="serial"`）と `demo_grid`（4×4 グリッド、`add_one_sleep` は 1 秒の sleep を含む）はいずれも大量の sleep を蓄積する。`__main__` は 6 つのデモを順に実行するため、全体の所要時間は数分に達することがある。
2. **循環グラフが自動停止しない**：4 つの循環グラフサンプルはいずれも明示的に `if_put_signal=False` を渡す。ノード関数はすべて `sleep_1`（入力をそのまま返し、例外をスローしない）を使用するため、タスクは無限にループする。実行前に **Ctrl+C** で手動終了できるよう準備しておくことを推奨。
3. **sleep 遅延の蓄積**：`square`、`sleep_1`、`add_one_sleep` はいずれも 1 秒の sleep を含み、タスク数が多いと総所要時間が明らかに増加する。
4. **アサーションなし**：フレームワークが起動・実行できることのみを検証し、結果の数値はチェックしない。

## 実行方法

```bash
python demo/demo_structure.py
```

> **注意**：`__main__` は `demo_chain()`、`demo_cross()`、`demo_grid()`、`demo_loop()`、`demo_complete()`、`demo_multi_cycle()` を順に呼び出す。うち `demo_loop`、`demo_complete`、`demo_multi_cycle` は循環グラフであり、継続的に実行される可能性があるため、**Ctrl+C** で手動終了できるように準備することを推奨。他の構造（`demo_network`、`demo_star` など）を実行したい場合は、`__main__` 内で対応する関数を直接呼び出すこと。

## 想定される出力と動作

ソースコードはオブザーバーを登録しておらず、`print` 文もないため、**タスクごとのログや `Summary` は出力されない**。ターミナルにはフレームワーク自身の実行ログのみが表示される。

- `demo_chain` / `demo_cross` / `demo_grid`：DAG（`if_put_signal` の既定値は `True`）であり、タスク処理後に自動的に終了する。`demo_chain` の 20 タスクはそれぞれ 1 秒 sleep を含む 5 ノードを直列に通過する。`demo_grid` では `Grid00` の入力 `range(10)` のうち `0` が `add_one_sleep` の `ValueError` を引き起こし、残りのタスクはグリッドに沿って伝播する。
- `demo_loop`：起動後、タスクは `NodeA → NodeB → NodeC → NodeA` の間を無限に循環し、プロセスは自ら終了しないため **Ctrl+C** が必要。
- `__main__` は `demo_loop()` の箇所でブロックされるため、同一プロセス内で後続の `demo_complete()` と `demo_multi_cycle()` は実行されない。これらの構造を観察するには個別に呼び出す必要がある。
- `demo_complete` / `demo_multi_cycle` も同様に `if_put_signal=False` を使用するため、単独で実行しても循環し続ける。

> タスクレベルの出力を確認したい場合は、ノードまたはグラフに `PrintObserver` を登録すればよい。本スクリプトは既定で何も出力しない。

## 依存関係

- `celestialflow`（`TaskGraph`、`TaskChain`、`TaskCross`、`TaskGrid`、`TaskLoop`、`TaskWheel`、`TaskComplete`、`TaskExecutor`）
- `demo_utils`
