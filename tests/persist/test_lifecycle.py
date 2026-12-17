import sqlite3

from celestialflow.observer import (
    TaskFailEvent,
    TaskInputEvent,
    TaskRetryEvent,
    TaskSkipEvent,
    TaskSuccessEvent,
    TerminationInputEvent,
    TerminationMergeEvent,
)
from celestialflow.persist.core_lifecycle import LifecycleObserver
from celestialflow.persist.util_sqlite import (
    load_event_parent_ids,
    load_event_record,
    load_task_error_records,
    load_task_result_records,
)


class TestLifecyclePersistence:
    def test_lifecycle_persistence(self, tmp_path, monkeypatch):
        """`LifecycleObserver` 应按生命周期维护 sqlite 状态与事件。"""
        monkeypatch.chdir(tmp_path)

        observer = LifecycleObserver()

        observer.start()
        try:
            observer.on_event(
                TaskInputEvent("s1", "data1", "(data1)", 1, (), "", 1.0)
            )
            observer.on_event(
                TaskFailEvent(
                    "s1", "data1", "(data1)", ValueError("oops"), 1, 21, 1.0
                )
            )

            observer.on_event(
                TaskInputEvent("s2", "data2", "(data2)", 2, (), "", 2.0)
            )
            observer.on_event(
                TaskSuccessEvent(
                    "s2", "data2", "(data2)", "ok2", "(ok2)", 0.0, 2, 3, 2.0
                )
            )
        finally:
            observer.stop()

        assert observer.db_path is not None
        assert observer.db_path.exists()
        assert observer.db_path.suffix == ".sqlite3"

        pairs = load_task_error_records(observer.db_path, "s1")
        assert len(pairs) == 1
        assert pairs[0][0] == "data1"
        assert pairs[0][1] == ("ValueError", "oops")
        assert load_event_record(observer.db_path, 1) == {
            "event_id": 1,
            "event_type": "task.input",
            "node": "s1",
            "ts": load_event_record(observer.db_path, 1)["ts"],
        }
        assert load_event_parent_ids(observer.db_path, 1) == []
        assert load_event_record(observer.db_path, 21) == {
            "event_id": 21,
            "event_type": "task.error",
            "node": "s1",
            "ts": load_event_record(observer.db_path, 21)["ts"],
        }
        assert load_event_parent_ids(observer.db_path, 21) == [1]
        assert load_event_record(observer.db_path, 3) == {
            "event_id": 3,
            "event_type": "task.success",
            "node": "s2",
            "ts": load_event_record(observer.db_path, 3)["ts"],
        }
        assert load_event_parent_ids(observer.db_path, 3) == [2]

        conn = sqlite3.connect(observer.db_path)
        try:
            rows = conn.execute(
                """
                SELECT input_event_id, current_event_id, ts, node, status, error_type, error_message, task_json, result_json
                FROM status
                ORDER BY id ASC
                """
            ).fetchall()
        finally:
            conn.close()

        assert [(row[0], row[1]) for row in rows] == [(1, 21), (2, 3)]
        assert [row[3:] for row in rows] == [
            ("s1", "failed", "ValueError", "oops", '"data1"', 'null'),
            ("s2", "success", "", "", '"data2"', '"ok2"'),
        ]
        assert rows[0][2] > 0
        assert rows[1][2] > 0

    def test_success_persistence(self, tmp_path, monkeypatch):
        """`LifecycleObserver` 应持久化 success 结果并可读回 task-result 对。"""
        monkeypatch.chdir(tmp_path)
        observer = LifecycleObserver()

        observer.start()
        try:
            observer.on_event(
                TaskInputEvent("s1", "task1", "(task1)", 1, (), "", 1.0)
            )
            observer.on_event(
                TaskSuccessEvent(
                    "s1", "task1", "(task1)", 100, "(100)", 0.0, 1, 2, 1.0
                )
            )
            observer.on_event(
                TaskInputEvent("s2", "task2", "(task2)", 3, (), "", 2.0)
            )
            observer.on_event(
                TaskSuccessEvent(
                    "s2", "task2", "(task2)", 200, "(200)", 0.0, 3, 4, 2.0
                )
            )
        finally:
            observer.stop()

        pairs = load_task_result_records(observer.db_path, "s1")
        assert pairs == [("task1", 100)]

    def test_retry_persistence(self, tmp_path, monkeypatch):
        """重试应更新 pending 记录的重试次数，最终晋升时保留该信息。"""
        monkeypatch.chdir(tmp_path)
        observer = LifecycleObserver()

        observer.start()
        try:
            # 重试后最终成功：错误信息应在晋升 success 时清空
            observer.on_event(
                TaskInputEvent("s1", "retry_ok", "(retry_ok)", 1, (), "", 1.0)
            )
            observer.on_event(
                TaskRetryEvent(
                    "s1",
                    "retry_ok",
                    "(retry_ok)",
                    ValueError("try 1"),
                    1,
                    0.0,
                    1,
                    retry_id=11,
                    timestamp=1.0,
                )
            )
            observer.on_event(
                TaskRetryEvent(
                    "s1",
                    "retry_ok",
                    "(retry_ok)",
                    ValueError("try 2"),
                    2,
                    0.0,
                    1,
                    retry_id=12,
                    timestamp=1.0,
                )
            )
            observer.on_event(
                TaskSuccessEvent(
                    "s1", "retry_ok", "(retry_ok)", "ok", "(ok)", 0.0, 1, 3, 1.0
                )
            )

            # 重试后最终失败：保留最新错误信息
            observer.on_event(
                TaskInputEvent("s2", "retry_fail", "(retry_fail)", 2, (), "", 2.0)
            )
            observer.on_event(
                TaskRetryEvent(
                    "s2",
                    "retry_fail",
                    "(retry_fail)",
                    ValueError("try 1"),
                    1,
                    0.0,
                    2,
                    retry_id=13,
                    timestamp=2.0,
                )
            )
            observer.on_event(
                TaskRetryEvent(
                    "s2",
                    "retry_fail",
                    "(retry_fail)",
                    ValueError("try 2"),
                    2,
                    0.0,
                    2,
                    retry_id=14,
                    timestamp=2.0,
                )
            )
            observer.on_event(
                TaskFailEvent(
                    "s2",
                    "retry_fail",
                    "(retry_fail)",
                    ValueError("final boom"),
                    2,
                    22,
                    2.0,
                )
            )
        finally:
            observer.stop()

        assert observer.db_path is not None
        assert load_event_parent_ids(observer.db_path, 11) == [1]
        assert load_event_parent_ids(observer.db_path, 12) == [1]
        assert load_event_parent_ids(observer.db_path, 13) == [2]
        assert load_event_parent_ids(observer.db_path, 14) == [2]
        assert load_event_parent_ids(observer.db_path, 3) == [1]
        assert load_event_parent_ids(observer.db_path, 22) == [2]
        conn = sqlite3.connect(observer.db_path)
        try:
            rows = conn.execute(
                """
                SELECT input_event_id, current_event_id, status, error_type, error_message, task_json, result_json
                     , retry_times
                FROM status
                ORDER BY id ASC
                """
            ).fetchall()
        finally:
            conn.close()

        assert [(row[0], row[1], row[7]) for row in rows] == [
            (1, 3, 2),
            (2, 22, 2),
        ]
        # 成功记录不携带错误信息，失败记录保留最终错误
        assert rows[0][2:7] == ("success", "", "", '"retry_ok"', '"ok"')
        assert rows[1][2:7] == ("failed", "ValueError", "final boom", '"retry_fail"', "null")

    def test_skip_persistence(self, tmp_path, monkeypatch):
        """`LifecycleObserver` 收到跳过事件时应把 pending 记录晋升为 skipped 并切换事件 ID。"""
        monkeypatch.chdir(tmp_path)
        observer = LifecycleObserver()

        observer.start()
        try:
            observer.on_event(
                TaskInputEvent("s1", "skip_me", "(skip_me)", 1, (), "", 1.0)
            )
            observer.on_event(
                TaskSkipEvent("s1", "skip_me", "(skip_me)", 1, 31, 1.0)
            )
            observer.on_event(
                TaskInputEvent("s2", "run_me", "(run_me)", 2, (), "", 2.0)
            )
            observer.on_event(
                TaskSuccessEvent(
                    "s2", "run_me", "(run_me)", "ok", "(ok)", 0.0, 2, 3, 2.0
                )
            )
        finally:
            observer.stop()

        assert observer.db_path is not None
        conn = sqlite3.connect(observer.db_path)
        try:
            rows = conn.execute(
                """
                SELECT input_event_id, current_event_id, status, error_type, error_message, task_json, result_json
                FROM status
                ORDER BY id ASC
                """
            ).fetchall()
        finally:
            conn.close()

        assert [(row[0], row[1], row[2]) for row in rows] == [(1, 31, "skipped"), (2, 3, "success")]
        assert rows[0][3:7] == ("", "", '"skip_me"', "null")

    def test_termination_events_persist_to_event_tables(self, tmp_path, monkeypatch):
        """终止相关事件应写入事件账本及其父边。"""
        monkeypatch.chdir(tmp_path)
        observer = LifecycleObserver()

        observer.start()
        try:
            observer.on_event(TerminationInputEvent("s1", 41, 1.0))
            observer.on_event(TerminationInputEvent("s1", 42, 1.0))
            observer.on_event(TerminationMergeEvent("s2", [41, 42], 50, 2.0))
        finally:
            observer.stop()

        assert observer.db_path is not None
        assert load_event_record(observer.db_path, 41) is not None
        assert load_event_record(observer.db_path, 41)["event_type"] == "termination.input"
        assert load_event_parent_ids(observer.db_path, 41) == []
        assert load_event_record(observer.db_path, 50) is not None
        assert load_event_record(observer.db_path, 50)["event_type"] == "termination.merge"
        assert load_event_parent_ids(observer.db_path, 50) == [41, 42]
