# demo/demo_utils.py

> 📅 最終更新日: 2026/11/26

## 役割

`demo/` ディレクトリ以下のデモスクリプトに共有のタスク関数と補助ツールを提供する。本ファイルはパッケージの一部ではなく、クラスも含まない。各デモは `from demo_utils import ...` でこれらの関数を直接再利用する。

## 関数とデモファイルの対応関係

```mermaid
flowchart TD
    subgraph Utils["demo_utils.py 関数"]
        direction TB
        Fib["fibonacci / fibonacci_async"]
        Sleep["sleep_1 / add_one_sleep"]
        Compute["square / add_offset / add_5 / add_10 / add_15"]
        Url["generate_urls / log_urls / download / parse<br/>および *_sleep 変種"]
        Download["download_to_file"]
        ETL["extract_record / transform_normalize<br/>transform_enrich / load_record"]
        Async["async_double / async_to_str"]
        Router["router_even"]
        Misc["no_op / sum_int"]
    end

    Fib --> Executor["demo_executor.py"]
    Fib --> Observer["demo_observer.py"]
    Fib --> Redis["demo_redis.py"]
    Sleep --> Structure["demo_structure.py"]
    Sleep --> Nodes["demo_nodes.py"]
    Sleep --> Web["demo_web.py"]
    Sleep --> Redis
    Compute --> Structure
    Url --> Nodes
    Download --> Redis
    ETL --> Graph["demo_graph.py"]
    Async --> Graph
    Router --> Nodes
    Misc --> Nodes
    Misc --> SkipDedup["demo_skip_dedup.py"]
    Misc --> Redis
```

> 図中では主要な依存関係のみを示す。`add_offset` は `add_5` / `add_10` / `add_15` から間接的にのみ使用され、純粋ロジック版の `generate_urls` / `log_urls` / `download` / `parse` は対応する `*_sleep` 変種から呼び出される。

## 汎用計算関数

| 関数 | 動作 |
|------|------|
| `fibonacci(n)` | 同期反復版フィボナッチ。時間計算量 O(n)。`n <= 0` で `ValueError` を送出し、`n == 1 or n == 2` で `1` を返す |
| `fibonacci_async(n)` | 非同期反復版。アルゴリズムは上記と同じ。8 ラウンドごとに `await asyncio.sleep(0)` でイベントループを譲渡する |
| `no_op(n)` | 入力をそのまま返す。`TaskSplitter` やタスクを透過させる必要があるノードでよく使用される |
| `sum_int(num)` | 反復可能な整数の総和を求める |
| `square(x)` | `sleep(1)` の後に `x * x` を返す。時間のかかるタスクのシミュレーションに使用 |
| `add_offset(x, offset=10)` | まず `x > 30` を検査して `ValueError` を送出し、次に `sleep(1)` して `x + offset` を返す |
| `add_5` / `add_10` / `add_15` | それぞれ `offset=5` / `10` / `15` で `add_offset` を呼び出す |

## sleep 変種

- `sleep_1(n)`：`sleep(1)` の後に入力 `n` をそのまま返す。循環グラフを継続的に流動させるために使用する。
- `add_one_sleep(n)`：`sleep(1)` の後に `n + 1` を返す。`n > 30` と `n == 0` で `ValueError` を送出する。ソースコード末尾には `n is None` の分岐も書かれているが、`None` は先に `n > 30` の比較箇所で `TypeError` を送出するため、この分岐は実際には到達不能である。

## URL 処理関数（demo_nodes 用）

純粋ロジック版：

- `generate_urls(x)`：`url_{x}_{i}` という形式のタプルを 1〜4 個返す。
- `log_urls(data)`：`data == ("url_1_0", "url_1_1")` のとき `ValueError` を送出し、それ以外では `Logged({data})` を返す。
- `download(url)`：URL に `url_3` が含まれるとき `ValueError` を送出し、それ以外では `Downloaded({url})` を返す。
- `parse(url)`：URL 中のすべての数字を抽出して整数に連結する。結果が偶数または 3 の倍数のとき `ValueError` を送出する（0 は偶数に属するため、これもエラーとなる）。

`*_sleep` 変種はまず `sleep(random.randint(4, 6))` を実行し、次に対応する純粋ロジック版を呼び出す：

- `generate_urls_sleep`
- `log_urls_sleep`
- `download_sleep`
- `parse_sleep`

`download_to_file(task: tuple[str, str])` は `(url, file_path)` を受け取る：

1. `requests.get(url, timeout=10)` でダウンロードし、`raise_for_status()` を実行する；
2. 対象ファイルの親ディレクトリを自動的に作成する；
3. バイナリモードでファイルに書き込む；
4. `"Downloaded {url} → {file_path}"` を返す。

あらゆる例外は `RuntimeError("Download failed: ...")` としてラップされる。

## ETL シミュレーション関数（demo_graph 用）

| 関数 | 動作 |
|------|------|
| `extract_record(raw_id)` | `sleep(0.5)` の後に `{"id": raw_id, "value": raw_id * 10, "label": "item_{raw_id}"}` を生成する |
| `transform_normalize(record)` | `sleep(0.3)` の後に `normalized = value / 100.0` を追加する |
| `transform_enrich(record)` | `sleep(0.3)` の後に `category = "even" / "odd"` を追加する |
| `load_record(record)` | `sleep(0.2)` の後に `"Saved record #{id} (category=...)"` を返す |

## 非同期補助関数（demo_graph 用）

- `async_double(n)`：`await asyncio.sleep(0.3)` の後に `n * 2` を返す。
- `async_to_str(n)`：`await asyncio.sleep(0.2)` の後に `f"result={n}"` を返す。

## ルーティング補助関数

- `router_even(n)`：`TaskRouter` デモ用のルーティング関数。偶数は `{"StageA": n}` を、奇数は `{"StageB": n}` を返す。

## 実行方法

本ファイルは共有モジュールであり、直接実行しない。いずれのパッケージにも属さないため、`demo/` ディレクトリでインポートする必要がある：

```bash
cd demo
python -c "from demo_utils import fibonacci, router_even; print(fibonacci(10)); print(router_even(4))"
```

出力：

```text
55
{'StageA': 4}
```

## 注意事項

1. **demo 専用**：`tests/` に対応するコピーはなく、本モジュールを参照するテストもない。単体テストでこれらのデモ関数に依存してはならない。
2. **`requests` のネットワーク依存**：`download_to_file` は外部ネットワークへのアクセス能力を必要とし、隔離されたネットワーク環境では使用できない。
3. **ダウンロードパスは呼び出し側が決定**：`download_to_file` のパスは引数に由来し、親ディレクトリが存在しない場合は自動的に作成される。`demo_redis.py` が渡すのは相対パス `temp/download/...` である。
4. **ランダム sleep**：URL の `*_sleep` 変種は毎回 4〜6 秒ランダムに待機するため、`demo_nodes.py` の完全な実行には数十秒かかる可能性がある。

## 依存

- `requests`
