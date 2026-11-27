# tests/persist/test_sqlite.py

> 📅 最后更新日期: 2026/11/26

## 作用

验证 `celestialflow.persist.util_sqlite` 中的 sqlite 工具函数，确保建表与索引、状态 / 事件归一化、单条插入、事件父边写入、状态迁移（failed / success / skipped / retry）、按 `input_event_id` 删除，以及按节点或事件 ID 的读取等功能正确可靠。

## 核心测试对象

被测函数全部来自 `celestialflow.persist.util_sqlite`：

| 函数 | 说明 |
|------|------|
| `connect_db` | 建立连接（`check_same_thread=False`、WAL、`synchronous=NORMAL`、`foreign_keys=ON`），创建 `status` / `events` / `event_parents` 表与索引 |
| `normalize_record` | 状态记录归一化；无 `input_event_id` 的元信息行返回 `None`；缺 `node` / `status` 抛 `KeyError`；`current_event_id` 缺省等于 `input_event_id` |
| `row_to_record_dict` | 把状态行转为对外字典，反序列化 `task_json` / `result_json` |
| `normalize_event_record` | 事件记录归一化；无 `event_id` 返回 `None`；缺 `event_type` / `node` 抛 `KeyError` |
| `row_to_event_dict` | 把事件行转为对外字典 |
| `insert_record` | 插入单条状态，元信息行返回 `False` |
| `insert_event` | 插入单条生命周期事件，元信息行返回 `False` |
| `insert_event_parents` | 为事件写入父边；父事件不存在时跳过，返回实际插入条数 |
| `promote_record_to_failed_by_input_event_id` | 按 `input_event_id` 把状态改为 failed，推进 `current_event_id` 并写错误信息 |
| `promote_record_to_success_by_input_event_id` | 按 `input_event_id` 把状态改为 success，推进 `current_event_id` 并写结果 |
| `update_retry_by_input_event_id` | 按 `input_event_id` 更新 pending 的重试次数 / 最近错误 / 当前事件指针，状态不变；记录不存在返回 `False` |
| `delete_record_by_input_event_id` | 按 `input_event_id` 删除状态 |
| `load_event_record` | 按事件 ID 读取事件，不存在返回 `None` |
| `load_event_parent_ids` | 按事件 ID 读取父事件 ID 列表（升序），不存在返回 `[]` |
| `load_task_error_records` | 按节点读取 `(task_json, (error_type, error_message))` 列表 |
| `load_task_result_records` | 按节点读取 `(task_json, result_json)` 列表 |

本文件另定义两个测试辅助函数（非被测对象）：

| 辅助函数 | 说明 |
|----------|------|
| `_insert_records(sqlite_path, records)` | 用 `connect_db` + `insert_record` 逐条写入，遇 `sqlite3.IntegrityError`（重复 `input_event_id`）跳过，返回实际写入条数 |
| `_fetch_records(sqlite_path, status)` | 用 `connect_db` 按 `status` 查询并用 `row_to_record_dict` 转成字典列表，供断言读取 |

## 表结构与索引

| 表 | 字段 |
|----|------|
| `status` | `id`、`input_event_id`、`current_event_id`、`ts`、`node`、`status`、`error_type`、`error_message`、`task_json`、`result_json`、`retry_times` |
| `events` | `event_id`、`event_type`、`node`、`ts` |
| `event_parents` | `event_id`、`parent_id` |

索引：

| 索引 | 作用 |
|------|------|
| `idx_status_input_event_id` | `status.input_event_id` 唯一索引 |
| `idx_status_current_event_id` | `status.current_event_id` 唯一索引 |
| `idx_status_status_id` | 按状态过滤并按 `id` 排序 |
| `idx_events_type_ts` | 按事件类型 + 时间查询 |
| `idx_events_node_ts` | 按节点 + 时间查询 |
| `idx_event_parents_parent_id` | 反查某事件的子事件 |

## 测试覆盖矩阵

| 测试类 | 用例数 | 覆盖目标 |
|--------|--------|---------|
| `TestSpliteUtils` | 17 | 建表与索引、状态 / 事件归一化、插入与读取、事件父边（含缺失父事件）、failed / success / retry 状态迁移、删除、按节点配对读取 |

> 测试类名 `TestSpliteUtils` 是历史拼写（应为 `TestSqliteUtils`），此处按源码保留。

## 关键测试场景

### `test_connect_db_creates_table_and_indices`

- `connect_db` 自动创建 `status` / `events` / `event_parents` 三张表。
- 断言 6 个索引均存在，并通过 `PRAGMA index_list(status)` 确认 `idx_status_input_event_id` 为唯一索引。
- 核对 `status` 字段顺序为 `id / input_event_id / current_event_id / ts / node / status / error_type / error_message / task_json / result_json / retry_times`，`events` 字段顺序为 `event_id / event_type / node / ts`。

### 归一化

- `normalize_record`：元信息行（仅 `timestamp` / `graph_name`）返回 `None`；有效记录补齐 `input_event_id` / `current_event_id`（默认等于输入事件 ID）、`retry_times=0`，并把 `task_json` 序列化为 JSON 字符串。
- `normalize_record` 缺少 `node` 或 `status` 时抛 `KeyError`，消息含对应字段名。
- `normalize_record` 只带旧字段 `event_id` 而没有 `input_event_id` 时返回 `None`，不再做旧字段兼容读取。
- `normalize_event_record`：无 `event_id` 返回 `None`；有效记录原样归一化；缺 `event_type` / `node` 抛 `KeyError`。

### 插入与读取

- `insert_record` 对元信息行返回 `False`，对有效记录返回 `True`；`_fetch_records` 读回时 `task_json` 已反序列化、`result_json` 为 `None`，`id` 按插入顺序自增。
- `insert_event` 对元信息行返回 `False`，有效事件返回 `True`；`insert_event_parents(conn, 2, [1]) == 1`。
- 事件 2 经 `row_to_event_dict` / `load_event_record` 读回字段一致，`load_event_parent_ids(db_path, 2) == [1]`。
- 读取不存在的事件：`load_event_record(..., 999) is None`，`load_event_parent_ids(..., 999) == []`。
- `insert_event_parents` 在父事件缺失（仅存在事件 2，父边为 `[1, 3]`）时返回 `0`，不触发外键错误，也不写入任何边。

### 状态迁移

- `promote_record_to_failed_by_input_event_id`：从 waiting 状态（`input_event_id=9`）推进到 `current_event_id=19`，写入 `status="failed"`、`ts=9.5`、`error_type="RuntimeError"`、`error_message="boom"`，返回 `True`。
- `promote_record_to_success_by_input_event_id`：从 pending（`input_event_id=8`）推进到 `current_event_id=18`，写入 `status="success"`、`ts=8.5` 与 `result_json`，`task_json` 保持不变。
- `update_retry_by_input_event_id`：对 pending（`input_event_id=7`）写入 `retry_times=2`、`ts`、`error_type` / `error_message` 与 `current_event_id=17`，状态仍为 `pending`，返回 `True`。
- 对不存在的 `input_event_id=999` 更新返回 `False`。

### 删除

- `delete_record_by_input_event_id(conn, 2)` 返回 `True`，剩余记录的 `input_event_id` 为 `[1, 3]`。

### 配对读取

- `load_task_error_records(db_path, "s1")` 只返回 s1 的 failed 记录，按 `id` 升序，元素为 `(task_json, (error_type, error_message))`。
- `load_task_result_records(db_path, "s8")` 返回 `[({"value": 8}, {"ok": True, "value": [1, 2, 3]})]`。

## 运行方式

```bash
# 全部执行
pytest tests/persist/test_sqlite.py -v

# 按关键字匹配
pytest tests/persist/test_sqlite.py -k "connect or normalize" -v
pytest tests/persist/test_sqlite.py -k "insert" -v
pytest tests/persist/test_sqlite.py -k "promote or retry" -v
pytest tests/persist/test_sqlite.py -k "delete" -v
pytest tests/persist/test_sqlite.py -k "load_task" -v
```

## 注意事项

- 测试使用 `tmp_path` fixture 创建临时 sqlite 文件，在测试结束后自动清理。
- `sample_errors` fixture 提供 3 条有效失败记录 + 1 条元信息行；有效记录使用 `input_event_id` 字段，另有用例验证只带旧字段 `event_id` 的记录不再被接受。`sqlite_path` fixture 提供 `tmp_path / "status.sqlite3"` 路径。
- 所有写操作都在 `connect_db` 返回的连接上执行，由测试自行 `commit()` 并 `close()`。
- `status.input_event_id` 与 `status.current_event_id` 均有唯一索引；因此 `_insert_records` 会捕获重复 `input_event_id` 引发的 `IntegrityError` 并跳过。
- 节点标识字段统一为 `node`，所有按节点读取 / 过滤的函数均以 `node` 为准。
- 相关实现位于 `src/celestialflow/persist/util_sqlite.py`。
