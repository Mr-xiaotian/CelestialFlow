# src/celestialflow/persist/util_sqlite.py

> 📅 最后更新日期: 2026/11/26

`persist/util_sqlite.py` 提供 SQLite 数据库的连接管理、状态快照读写与事件账本读写工具，是 `LifecycleSpout` 的底层存储引擎。

函数按**连接生命周期的归属**分为两类：

- **复用调用方连接的写操作**：显式接收 `sqlite3.Connection`，由调用方（`LifecycleSpout`）负责打开 / `commit()` / 关闭；
- **自持连接的读取操作**：内部自行 `connect_db()` 并在 `finally` 中 `close()`。

序列化工具（`normalize_record` / `row_to_record_dict` / `normalize_event_record` / `row_to_event_dict`）不接触连接。

## 核心函数概览

| 函数 | 签名要点 | 说明 |
|------|---------|------|
| `connect_db` | `(db_path) -> Connection` | 创建连接、配置 PRAGMA、确保三张表与索引存在 |
| `normalize_record` | `(record) -> dict \| None` | 归一化状态记录为 sqlite 可写参数字典；缺少 `input_event_id` 时返回 `None` |
| `row_to_record_dict` | `(row) -> dict` | 将 `sqlite3.Row` 还原为对外状态字典 |
| `normalize_event_record` | `(record) -> dict \| None` | 归一化事件记录；缺少 `event_id` 时返回 `None` |
| `row_to_event_dict` | `(row) -> dict` | 将 `sqlite3.Row` 还原为对外事件字典 |
| `insert_record` | `(conn, record) -> bool` | 插入一条状态快照（如 `pending`） |
| `insert_event` | `(conn, event) -> bool` | 插入一条事件账本记录 |
| `insert_event_parents` | `(conn, event_id, parent_ids) -> int` | 为事件写入父边，返回实际插入数量 |
| `promote_record_to_success_by_input_event_id` | `(conn, input_event_id, current_event_id, result, *, ts) -> bool` | 晋升为 `success` 并写入结果 |
| `promote_record_to_failed_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts, error_type="", error_message="") -> bool` | 晋升为 `failed` 并推进当前事件指针 |
| `promote_record_to_skipped_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts) -> bool` | 晋升为 `skipped` 并推进当前事件指针 |
| `update_retry_by_input_event_id` | `(conn, input_event_id, current_event_id, *, ts, retry_times, error_type="", error_message="") -> bool` | 保持 pending，更新重试次数、最近一次错误与当前事件指针 |
| `delete_record_by_input_event_id` | `(conn, input_event_id) -> bool` | 按 `input_event_id` 删除状态 |
| `load_event_record` | `(db_path, event_id) -> dict \| None` | 读取单个事件记录 |
| `load_event_parent_ids` | `(db_path, event_id) -> list[int]` | 读取某事件的全部父事件 ID（升序） |
| `load_tasks_grouped_by_node` | `(db_path, statuses=("failed", "pending")) -> dict[str, list[dict]]` | 按 node 分组读取指定状态 |
| `load_task_error_records` | `(db_path, node) -> list[tuple[task, (error_type, error_message)]]` | 读取某 node 的失败任务与错误配对 |
| `load_task_result_records` | `(db_path, node) -> list[tuple[task, result]]` | 读取某 node 的成功任务与结果配对 |

> 私有辅助 `_ensure_table(conn)` 只被 `connect_db` 调用，不对外暴露。

```mermaid
flowchart LR
    subgraph Write["写路径（复用 conn）"]
        W1[insert_record]
        W2[insert_event]
        W3[insert_event_parents]
        W4[promote_record_to_*_by_input_event_id]
        W5[update_retry_by_input_event_id]
        W6[delete_record_by_input_event_id]
    end
    subgraph Read["读路径（自持 conn）"]
        R1[load_event_record]
        R2[load_event_parent_ids]
        R3[load_tasks_grouped_by_node]
        R4[load_task_error_records]
        R5[load_task_result_records]
    end
    Spout[LifecycleSpout] -->|持有 conn| Write
    W1 --> Status[(status 表)]
    W4 --> Status
    W5 --> Status
    W6 --> Status
    W2 --> Events[(events 表)]
    W3 --> Parents[(event_parents 表)]
    Read -->|connect_db + close| Status
    Read -->|connect_db + close| Events
    Read -->|connect_db + close| Parents
```

## 数据库表结构

数据库包含三张表：一张**状态快照表**与两张**事件账本表**。

### status（状态快照）

```sql
CREATE TABLE IF NOT EXISTS status (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    input_event_id INTEGER NOT NULL,
    current_event_id INTEGER NOT NULL,
    ts REAL,
    node TEXT NOT NULL,
    status TEXT NOT NULL,
    error_type TEXT NOT NULL DEFAULT '',
    error_message TEXT NOT NULL DEFAULT '',
    task_json TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT 'null',
    retry_times INTEGER NOT NULL DEFAULT 0
)
```

- `input_event_id`：任务的稳定身份，等于 `TaskInputEvent.input_id`，所有晋升 / 重试更新都以它定位；
- `current_event_id`：当前状态对应的最新事件 ID，随 success / failed / skipped / retry 推进；
- `status`：`pending` / `success` / `failed` / `skipped`；
- `task_json` / `result_json`：JSON 字符串列；`error_type` / `error_message` / `retry_times` 保存错误与重试信息。

### events（不可变事件账本）

```sql
CREATE TABLE IF NOT EXISTS events (
    event_id INTEGER PRIMARY KEY,
    event_type TEXT NOT NULL,
    node TEXT NOT NULL,
    ts REAL NOT NULL
)
```

`event_type` 取 `runtime.util_types.CTreeEvent` 中的常量：`task.input` / `task.success` / `task.error` / `task.retry` / `task.skip` / `termination.input` / `termination.merge`。

### event_parents（事件血缘）

```sql
CREATE TABLE IF NOT EXISTS event_parents (
    event_id INTEGER NOT NULL,
    parent_id INTEGER NOT NULL,
    PRIMARY KEY (event_id, parent_id),
    FOREIGN KEY (event_id) REFERENCES events(event_id) ON DELETE CASCADE,
    FOREIGN KEY (parent_id) REFERENCES events(event_id) ON DELETE CASCADE
)
```

**索引：**

- `idx_status_input_event_id`（UNIQUE）：按 `input_event_id` 快速定位，保证一个输入事件只有一条状态
- `idx_status_current_event_id`（UNIQUE）：按 `current_event_id` 快速定位，保证每个事件至多对应一条状态
- `idx_status_status_id`：按 `(status, id)` 组合查询
- `idx_events_type_ts`：按 `(event_type, ts)` 查询事件
- `idx_events_node_ts`：按 `(node, ts)` 查询事件
- `idx_event_parents_parent_id`：按 `parent_id` 反查子事件

> 不提供旧库迁移：只存在旧表 `records` 或缺少新字段的数据库不会被自动升级，需删除旧库后重建。

> 表中的 `node` 字段标识任务所属节点（业务字段，须由调用方显式写入）。

## 连接管理

### connect_db

```python
def connect_db(db_path: str | Path) -> sqlite3.Connection:
```

- 先 `mkdir(parents=True, exist_ok=True)` 创建父目录；
- 自动配置 PRAGMA：
  - `journal_mode=WAL` — 写操作不阻塞读
  - `synchronous=NORMAL` — 平衡性能与安全
  - `foreign_keys=ON` — 启用外键约束（`event_parents` 级联删除依赖它）
- `check_same_thread=False` — 允许跨线程使用（使用端 spout 仅有单个消费线程）；
- `row_factory = sqlite3.Row`，因此查询结果可按列名取值；
- 最后调用 `_ensure_table(conn)` 建表、补列、建索引并 `commit()`。

> 本函数**只负责创建**连接，关闭与提交由调用方负责。

## 记录序列化

### normalize_record

```python
def normalize_record(record: dict[str, Any]) -> dict[str, Any] | None:
```

- `input_event_id` 直接取 `record["input_event_id"]`；缺失时返回 `None`（非业务记录被忽略，不再接受旧字段 `event_id`）。
- `current_event_id` 缺失时默认与 `input_event_id` 相同。
- 业务记录必须显式提供 `node`、`status` 与 `task_json`。
- 输出为标准参数字典：`input_event_id` / `current_event_id` / `node` / `status` / `error_type` / `error_message` / `ts` / `task_json` / `result_json` / `retry_times`；其中 `task_json` / `result_json` 为 `json.dumps(..., ensure_ascii=False)` 结果。
- 缺省值：`error_type` / `error_message` 为空字符串，`ts` 为 `0.0`，`retry_times` 为 `0`。

### row_to_record_dict

```python
def row_to_record_dict(row: sqlite3.Row) -> dict[str, Any]:
```

将 sqlite 状态行转换为对外记录字典（`id` / `input_event_id` / `current_event_id` / `ts` / `node` / `status` / `error_type` / `error_message` / `task_json` / `result_json` / `retry_times`），其中 `task_json` / `result_json` 经 `json.loads` 还原。

### normalize_event_record

```python
def normalize_event_record(record: dict[str, Any]) -> dict[str, Any] | None:
```

- 缺少 `event_id` 时返回 `None`（非业务记录被忽略）。
- 业务事件必须显式提供 `event_type` 与 `node`。
- 输出为 `event_id` / `event_type` / `node` / `ts`（`ts` 缺省为 `0.0`）。

### row_to_event_dict

```python
def row_to_event_dict(row: sqlite3.Row) -> dict[str, Any]:
```

将 sqlite 事件行转换为对外字典（`event_id` / `event_type` / `node` / `ts`）。

## 写操作（复用调用方连接）

以下函数接收 `conn`，**不提交也不关闭**，由调用方在改动后自行 `commit()`。除 `insert_event_parents` 返回插入条数外，返回值均为 `bool`，表示是否实际影响到记录（`cursor.rowcount > 0`；`insert_*` 在成功执行 INSERT 后返回 `True`，非业务记录被忽略时返回 `False`）。

| 函数 | 行为 |
|------|------|
| `insert_record(conn, record)` | 归一化后 INSERT 到 `status`；依赖 `input_event_id` 唯一索引，重复写入会抛 `sqlite3.IntegrityError` |
| `insert_event(conn, event)` | 归一化后 INSERT 到 `events`；`event_id` 为主键，重复写入会抛 `sqlite3.IntegrityError` |
| `insert_event_parents(conn, event_id, parent_ids)` | 为 `event_id` 逐条写入 `(event_id, parent_id)`；**仅当父事件已在 `events` 中存在**时才写入，缺失的父事件被跳过；返回实际插入数量 |
| `promote_record_to_success_by_input_event_id(conn, input_event_id, current_event_id, result, *, ts)` | `status='success'`，写入 `ts` 与 `result_json`，`current_event_id` 推进到成功事件，同时清空 `error_type` / `error_message` |
| `promote_record_to_failed_by_input_event_id(conn, input_event_id, current_event_id, *, ts, error_type="", error_message="")` | `status='failed'`，写入 `ts`、错误信息，`current_event_id` 推进到错误事件 |
| `promote_record_to_skipped_by_input_event_id(conn, input_event_id, current_event_id, *, ts)` | `status='skipped'`，写入 `ts`，推进 `current_event_id`，清空错误字段 |
| `update_retry_by_input_event_id(conn, input_event_id, current_event_id, *, ts, retry_times, error_type="", error_message="")` | 只更新 `current_event_id` / `retry_times` / `ts` / 错误信息，**不改变** `status`（保持 pending） |
| `delete_record_by_input_event_id(conn, input_event_id)` | `DELETE FROM status WHERE input_event_id = ?` |

> 所有状态更新均以 **`input_event_id`** 为定位条件；`current_event_id` 只是被写入的当前事件指针，不会改变任务身份。由于 `input_event_id` 与 `current_event_id` 都有唯一索引，重复初始化同一条任务的状态或把两条状态指向同一事件都会触发 `sqlite3.IntegrityError`。

## 读操作（自持连接）

以下函数内部调用 `connect_db(db_path)`，在 `finally` 中 `close()`，调用方无需管理连接。

### load_event_record

```python
def load_event_record(db_path: str | Path, event_id: int) -> dict[str, Any] | None:
```

按 `event_id` 读取 `events` 表；不存在时返回 `None`。

### load_event_parent_ids

```python
def load_event_parent_ids(db_path: str | Path, event_id: int) -> list[int]:
```

按 `event_id` 读取 `event_parents` 中的全部 `parent_id`，按升序返回。

### load_tasks_grouped_by_node

```python
def load_tasks_grouped_by_node(
    db_path: str | Path,
    statuses: Iterable[str] = ("failed", "pending"),
) -> dict[str, list[dict[str, Any]]]:
```

- `statuses` 为空时直接返回 `{}`；
- 以 `ORDER BY node ASC, id ASC` 读取；
- 返回 `{node_name: [{"task_json": task, "error_type": str, "status": str}, ...]}`，其中 `task_json` 已 `json.loads` 还原为 Python 对象。

### load_task_error_records

```python
def load_task_error_records(
    db_path: str | Path, node: str
) -> list[tuple[Any, tuple[str, str]]]:
```

读取指定 node 中 `status='failed'` 的记录，按 `id ASC` 返回 `[(task, (error_type, error_message)), ...]`。

### load_task_result_records

```python
def load_task_result_records(db_path: str | Path, node: str) -> list[tuple[Any, Any]]:
```

读取指定 node 中 `status='success'` 的记录，按 `id ASC` 返回 `[(task, result), ...]`。

## 使用示例

### 基本写入与读取

```python
from celestialflow.persist.util_sqlite import (
    connect_db,
    insert_event,
    insert_event_parents,
    insert_record,
    load_task_result_records,
    promote_record_to_success_by_input_event_id,
)

# 1. 创建连接（自动配置 + 建表）
conn = connect_db("test_data.sqlite3")

# 2. 写入输入事件与 pending 状态
insert_event(
    conn,
    {"event_id": 1, "event_type": "task.input", "node": "StageA", "ts": 0.0},
)
insert_record(
    conn,
    {
        "input_event_id": 1,
        "current_event_id": 1,
        "ts": 0.0,
        "node": "StageA",
        "status": "pending",
        "task_json": {"x": 1},
    },
)

# 3. 写入成功事件（父边指向输入事件），并把状态晋升为 success
insert_event(
    conn,
    {"event_id": 2, "event_type": "task.success", "node": "StageA", "ts": 0.1},
)
insert_event_parents(conn, 2, [1])
promote_record_to_success_by_input_event_id(conn, 1, 2, {"y": 2}, ts=0.1)
conn.commit()
conn.close()

# 4. 读取时由函数自行管理连接
for task, result in load_task_result_records("test_data.sqlite3", node="StageA"):
    print(task, "->", result)
```

### 追溯事件血缘

```python
from celestialflow.persist.util_sqlite import load_event_parent_ids, load_event_record

db_path = "lifecycles/2026-11-26/flow_lifecycle(10-00-00-123).sqlite3"
event = load_event_record(db_path, 2)
parents = load_event_parent_ids(db_path, 2)
print(event)  # {'event_id': 2, 'event_type': 'task.success', 'node': 'StageA', 'ts': ...}
print(parents)  # [1]
```

### 按 node 分组加载

```python
from celestialflow.persist.util_sqlite import load_tasks_grouped_by_node

grouped = load_tasks_grouped_by_node(
    "lifecycles/2026-10-30/flow_lifecycle(10-00-00-123).sqlite3",
    ("failed", "pending"),
)
for node_name, items in grouped.items():
    print(node_name, len(items))
```

### 读取任务错误 / 结果配对

```python
from celestialflow.persist.util_sqlite import (
    load_task_error_records,
    load_task_result_records,
)

db_path = "lifecycles/2026-10-30/flow_lifecycle(10-00-00-123).sqlite3"
errors = load_task_error_records(
    db_path, node="StageA"
)  # [(task, (error_type, error_message))]
results = load_task_result_records(db_path, node="StageA")  # [(task, result)]
```

## 注意事项

1. **连接归属**：写操作（`insert_*` / `promote_*` / `update_retry` / `delete`）需要调用方传入 `conn` 并手动 `commit()`；所有 `load_*` 读取函数在内部自行建立并关闭连接。
2. **状态身份稳定**：`status` 以 `input_event_id` 标识任务，晋升 / 重试只更新 `current_event_id`，不会改写 `input_event_id`。
3. **唯一性**：`input_event_id` 与 `current_event_id` 均有唯一索引；`insert_record` / `insert_event` 使用普通 `INSERT`，重复写入会抛 `sqlite3.IntegrityError`，调用方需自行处理。
4. **事件血缘**：`insert_event_parents` 只连接已存在的父事件；应先写父事件再写子事件，否则该父边会被静默跳过。`event_parents` 对 `events` 建有级联外键。
5. **过滤规则**：`normalize_record` 会过滤掉缺少 `input_event_id`（且无旧 `event_id`）的记录（返回 `None`），`insert_record` 随即返回 `False`；`normalize_event_record` 对缺少 `event_id` 的记录同理。
6. **JSON 字段**：`task_json` 与 `result_json` 在库中是 `json.dumps` 后的字符串；`row_to_record_dict` 与各 `load_*` 函数读取时会 `json.loads` 还原。
7. **`retry_times`**：由 `update_retry_by_input_event_id` 维护，用于记录任务在晋升前的重试次数。
8. **业务字段显式写入**：`node` 与 `status` 为业务字段，须由调用方（如 `LifecycleObserver` 构造的记录）在写入状态时显式提供，`normalize_record` 不做默认推断。
