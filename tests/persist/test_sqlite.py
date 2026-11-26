import json
import sqlite3

import pytest

from celestialflow.persist.util_sqlite import (
    connect_db,
    delete_record_by_input_event_id,
    insert_event,
    insert_event_parents,
    insert_record,
    load_event_parent_ids,
    load_event_record,
    load_task_error_records,
    load_task_result_records,
    normalize_event_record,
    normalize_record,
    promote_record_to_failed_by_input_event_id,
    promote_record_to_success_by_input_event_id,
    row_to_event_dict,
    row_to_record_dict,
    update_retry_by_input_event_id,
)


def _insert_records(sqlite_path, records: list[dict[str, object]]) -> int:
    """测试辅助：直接向 sqlite 追加状态，重复 input_event_id 时跳过。"""
    conn = connect_db(sqlite_path)
    try:
        inserted = 0
        for record in records:
            try:
                if insert_record(conn, record):
                    inserted += 1
            except sqlite3.IntegrityError:
                continue
        conn.commit()
        return inserted
    finally:
        conn.close()


def _fetch_records(sqlite_path, status: str = "failed") -> list[dict[str, object]]:
    """测试辅助：按状态读取当前 sqlite 中的状态快照。"""
    conn = connect_db(sqlite_path)
    try:
        rows = conn.execute(
            """
            SELECT id, input_event_id, current_event_id, ts, node, status, error_type, error_message, task_json
                 , result_json, retry_times
            FROM status
            WHERE status = ?
            ORDER BY id ASC
            """,
            [status],
        ).fetchall()
        return [row_to_record_dict(row) for row in rows]
    finally:
        conn.close()


@pytest.fixture
def sample_errors():
    """创建一组用于 sqlite 错误工具测试的样本记录。"""
    return [
        {"timestamp": "meta-only", "graph_name": "demo"},
        {
            "ts": 1.0,
            "node": "s1",
            "status": "failed",
            "input_event_id": 1,
            "error_type": "ValueError",
            "error_message": "bad value",
            "task_json": {"id": 1, "label": "TaskOne"},
        },
        {
            "ts": 2.0,
            "node": "s2",
            "status": "failed",
            "input_event_id": 2,
            "error_type": "RuntimeError",
            "error_message": "boom happened",
            "task_json": ["A", "B"],
        },
        {
            "ts": 3.0,
            "node": "s1",
            "status": "failed",
            "input_event_id": 3,
            "error_type": "TypeError",
            "error_message": "wrong type",
            "task_json": "PlainTask",
        },
    ]


@pytest.fixture
def sqlite_path(tmp_path):
    """创建临时 sqlite 文件路径。"""
    return tmp_path / "status.sqlite3"


class TestSpliteUtils:
    def test_connect_db_creates_table_and_indices(self, sqlite_path):
        """测试建立连接时会自动创建 status 表和必要索引。"""
        conn = connect_db(sqlite_path)
        try:
            table_names = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            index_names = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index'"
                ).fetchall()
            }
            index_list = conn.execute("PRAGMA index_list(status)").fetchall()
            result_info = conn.execute("PRAGMA table_info(status)").fetchall()
            event_info = conn.execute("PRAGMA table_info(events)").fetchall()
        finally:
            conn.close()

        assert "status" in table_names
        assert "events" in table_names
        assert "event_parents" in table_names
        assert "idx_status_input_event_id" in index_names
        assert "idx_status_current_event_id" in index_names
        assert "idx_status_status_id" in index_names
        assert "idx_events_type_ts" in index_names
        assert "idx_events_node_ts" in index_names
        assert "idx_event_parents_parent_id" in index_names
        assert any(
            row[1] == "idx_status_input_event_id" and row[2] == 1
            for row in index_list
        )
        assert [row[1] for row in result_info] == [
            "id",
            "input_event_id",
            "current_event_id",
            "ts",
            "node",
            "status",
            "error_type",
            "error_message",
            "task_json",
            "result_json",
            "retry_times",
        ]
        assert [row[1] for row in event_info] == [
            "event_id",
            "event_type",
            "node",
            "ts",
        ]
        assert any(row[1] == "result_json" for row in result_info)

    def test_normalize_record(self, sample_errors):
        """测试错误记录会被归一化为 sqlite 可写格式。"""
        assert normalize_record(sample_errors[0]) is None

        normalized = normalize_record(sample_errors[1])

        assert normalized is not None
        assert normalized["input_event_id"] == 1
        assert normalized["current_event_id"] == 1
        assert normalized["node"] == "s1"
        assert normalized["status"] == "failed"
        assert normalized["error_type"] == "ValueError"
        assert normalized["error_message"] == "bad value"
        assert normalized["ts"] == 1.0
        assert normalized["retry_times"] == 0
        assert json.loads(normalized["task_json"]) == {"id": 1, "label": "TaskOne"}

    def test_normalize_record_requires_node_and_status(self):
        """测试业务记录必须显式提供 node 与 status。"""
        with pytest.raises(KeyError, match="node"):
            normalize_record({"input_event_id": 1, "status": "failed", "task_json": {}})

        with pytest.raises(KeyError, match="status"):
            normalize_record({"input_event_id": 1, "node": "s1", "task_json": {}})

    def test_normalize_record_requires_input_event_id(self):
        """测试只带旧字段 event_id 的记录不再被接受。"""
        assert (
            normalize_record(
                {
                    "event_id": 1,
                    "node": "s1",
                    "status": "failed",
                    "task_json": {},
                }
            )
            is None
        )

    def test_normalize_event_record(self):
        """测试事件记录会被归一化为 sqlite 可写格式。"""
        assert normalize_event_record({"meta": "only"}) is None

        normalized = normalize_event_record(
            {
                "event_id": 7,
                "event_type": "task.success",
                "node": "s1",
                "ts": 7.5,
            }
        )

        assert normalized is not None
        assert normalized == {
            "event_id": 7,
            "event_type": "task.success",
            "node": "s1",
            "ts": 7.5,
        }

    def test_normalize_event_record_requires_event_type_and_node(self):
        """测试事件记录必须显式提供 event_type 与 node。"""
        with pytest.raises(KeyError, match="event_type"):
            normalize_event_record({"event_id": 1, "node": "s1"})

        with pytest.raises(KeyError, match="node"):
            normalize_event_record({"event_id": 1, "event_type": "task.input"})

    def test_insert_and_load_records(self, sqlite_path, sample_errors):
        """测试单条插入会忽略元信息，并能正常读回错误记录。"""
        conn = connect_db(sqlite_path)
        try:
            assert insert_record(conn, sample_errors[0]) is False
            assert insert_record(conn, sample_errors[1]) is True
            assert insert_record(conn, sample_errors[2]) is True
            conn.commit()
        finally:
            conn.close()

        records = _fetch_records(sqlite_path)

        assert len(records) == 2
        assert records[0]["id"] == 1
        assert records[0]["input_event_id"] == 1
        assert records[0]["current_event_id"] == 1
        assert records[0]["ts"] == 1.0
        assert records[0]["task_json"] == {"id": 1, "label": "TaskOne"}
        assert records[0]["result_json"] is None
        assert records[1]["id"] == 2
        assert records[1]["input_event_id"] == 2
        assert records[1]["current_event_id"] == 2
        assert records[1]["ts"] == 2.0
        assert records[1]["task_json"] == ["A", "B"]
        assert records[1]["result_json"] is None

    def test_insert_and_load_events(self, sqlite_path):
        """测试单条事件插入与父边读取。"""
        conn = connect_db(sqlite_path)
        try:
            assert insert_event(conn, {"meta": "only"}) is False
            assert (
                insert_event(
                    conn,
                    {
                        "event_id": 1,
                        "event_type": "task.input",
                        "node": "s1",
                        "ts": 1.0,
                    },
                )
                is True
            )
            assert (
                insert_event(
                    conn,
                    {
                        "event_id": 2,
                        "event_type": "task.success",
                        "node": "s1",
                        "ts": 2.0,
                    },
                )
                is True
            )
            assert insert_event_parents(conn, 2, [1]) == 1
            conn.commit()
            row = conn.execute(
                """
                SELECT event_id, event_type, node, ts
                FROM events
                WHERE event_id = 2
                """
            ).fetchone()
        finally:
            conn.close()

        assert row is not None
        assert row_to_event_dict(row) == {
            "event_id": 2,
            "event_type": "task.success",
            "node": "s1",
            "ts": 2.0,
        }
        assert load_event_record(sqlite_path, 2) == {
            "event_id": 2,
            "event_type": "task.success",
            "node": "s1",
            "ts": 2.0,
        }
        assert load_event_parent_ids(sqlite_path, 2) == [1]

    def test_load_missing_event_record(self, sqlite_path):
        """测试读取不存在的事件时返回 None。"""
        assert load_event_record(sqlite_path, 999) is None
        assert load_event_parent_ids(sqlite_path, 999) == []

    def test_insert_event_parents_skips_missing_parent_events(self, sqlite_path):
        """测试缺失父事件时应跳过该父边，而不是触发外键错误。"""
        conn = connect_db(sqlite_path)
        try:
            assert (
                insert_event(
                    conn,
                    {
                        "event_id": 2,
                        "event_type": "termination.merge",
                        "node": "s1",
                        "ts": 2.0,
                    },
                )
                is True
            )
            assert insert_event_parents(conn, 2, [1, 3]) == 0
            conn.commit()
        finally:
            conn.close()

        assert load_event_parent_ids(sqlite_path, 2) == []

    def test_promote_record_to_failed_by_input_event_id(self, sqlite_path, sample_errors):
        """测试按 input_event_id 更新状态与错误信息。"""
        waiting_record = {
            "input_event_id": 9,
            "node": "s9",
            "status": "waiting",
            "task_json": {"value": 9},
        }
        appended = _insert_records(sqlite_path, [waiting_record])
        assert appended == 1

        conn = connect_db(sqlite_path)
        try:
            updated = promote_record_to_failed_by_input_event_id(
                conn,
                9,
                19,
                ts=9.5,
                error_type="RuntimeError",
                error_message="boom",
            )
            conn.commit()
        finally:
            conn.close()

        assert updated is True
        failed_records = _fetch_records(sqlite_path, "failed")
        assert len(failed_records) == 1
        assert failed_records[0]["input_event_id"] == 9
        assert failed_records[0]["current_event_id"] == 19
        assert failed_records[0]["status"] == "failed"
        assert failed_records[0]["ts"] == 9.5
        assert failed_records[0]["error_type"] == "RuntimeError"
        assert failed_records[0]["error_message"] == "boom"

    def test_promote_record_to_success_by_input_event_id(self, sqlite_path):
        """测试按 input_event_id 将状态晋升为 success 并写入结果。"""
        pending_record = {
            "input_event_id": 8,
            "node": "s8",
            "status": "pending",
            "task_json": {"value": 8},
        }
        appended = _insert_records(sqlite_path, [pending_record])
        assert appended == 1

        conn = connect_db(sqlite_path)
        try:
            updated = promote_record_to_success_by_input_event_id(
                conn,
                8,
                18,
                {"ok": True, "value": [1, 2, 3]},
                ts=8.5,
            )
            conn.commit()
        finally:
            conn.close()

        assert updated is True
        success_records = _fetch_records(sqlite_path, "success")
        assert len(success_records) == 1
        assert success_records[0]["input_event_id"] == 8
        assert success_records[0]["current_event_id"] == 18
        assert success_records[0]["status"] == "success"
        assert success_records[0]["ts"] == 8.5
        assert success_records[0]["result_json"] == {"ok": True, "value": [1, 2, 3]}
        assert success_records[0]["task_json"] == {"value": 8}

    def test_update_retry_by_input_event_id(self, sqlite_path):
        """测试按 input_event_id 更新 pending 状态的重试信息，状态保持不变。"""
        pending_record = {
            "input_event_id": 7,
            "node": "s7",
            "status": "pending",
            "task_json": {"value": 7},
        }
        appended = _insert_records(sqlite_path, [pending_record])
        assert appended == 1

        conn = connect_db(sqlite_path)
        try:
            updated = update_retry_by_input_event_id(
                conn,
                7,
                17,
                ts=7.5,
                retry_times=2,
                error_type="ValueError",
                error_message="try failed",
            )
            conn.commit()
        finally:
            conn.close()

        assert updated is True
        pending_records = _fetch_records(sqlite_path, "pending")
        assert len(pending_records) == 1
        assert pending_records[0]["status"] == "pending"
        assert pending_records[0]["input_event_id"] == 7
        assert pending_records[0]["current_event_id"] == 17
        assert pending_records[0]["retry_times"] == 2
        assert pending_records[0]["error_type"] == "ValueError"
        assert pending_records[0]["error_message"] == "try failed"
        assert pending_records[0]["ts"] == 7.5

    def test_update_retry_by_input_event_id_missing_record(self, sqlite_path):
        """测试更新不存在的 input_event_id 时应返回 False。"""
        conn = connect_db(sqlite_path)
        try:
            updated = update_retry_by_input_event_id(
                conn,
                999,
                1999,
                ts=1.0,
                retry_times=1,
                error_type="ValueError",
                error_message="boom",
            )
            conn.commit()
        finally:
            conn.close()

        assert updated is False

    def test_delete_record_by_input_event_id(self, sqlite_path, sample_errors):
        """测试按 input_event_id 删除状态。"""
        appended = _insert_records(sqlite_path, sample_errors[1:])
        assert appended == 3

        conn = connect_db(sqlite_path)
        try:
            deleted = delete_record_by_input_event_id(conn, 2)
            conn.commit()
        finally:
            conn.close()

        assert deleted is True
        assert [item["input_event_id"] for item in _fetch_records(sqlite_path)] == [1, 3]

    def test_load_task_error_records_and_grouping(self, sqlite_path, sample_errors):
        """测试任务-错误配对读取以及按 node 聚合。"""
        appended = _insert_records(sqlite_path, sample_errors)
        assert appended == 3

        pairs = load_task_error_records(sqlite_path, "s1")
        assert len(pairs) == 2
        assert pairs[0][0] == {"id": 1, "label": "TaskOne"}
        assert pairs[0][1] == ("ValueError", "bad value")
        assert pairs[1][0] == "PlainTask"
        assert pairs[1][1] == ("TypeError", "wrong type")

    def test_load_task_result_records(self, sqlite_path):
        """测试任务-结果配对读取。"""
        pending_record = {
            "input_event_id": 8,
            "node": "s8",
            "status": "pending",
            "task_json": {"value": 8},
        }
        appended = _insert_records(sqlite_path, [pending_record])
        assert appended == 1

        conn = connect_db(sqlite_path)
        try:
            updated = promote_record_to_success_by_input_event_id(
                conn,
                8,
                18,
                {"ok": True, "value": [1, 2, 3]},
                ts=8.5,
            )
            conn.commit()
        finally:
            conn.close()

        assert updated is True
        pairs = load_task_result_records(sqlite_path, "s8")
        assert pairs == [({"value": 8}, {"ok": True, "value": [1, 2, 3]})]
