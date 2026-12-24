import os
import sys
import tempfile
import threading
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VENV_SITE = os.path.join(_ROOT, "venv", "Lib", "site-packages")
for _p in (_ROOT, _VENV_SITE):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

import psycopg2
import database
import report_manager
import reports


class TestDatabasePool(unittest.TestCase):
    def setUp(self):
        database._pool = None

    def tearDown(self):
        database._pool = None

    def test_pool_reset_calls_closeall_and_avoids_double_putconn(self):
        broken_conn = MagicMock()
        broken_conn.closed = 1
        old_pool = MagicMock()
        old_pool.getconn.return_value = broken_conn

        good_conn = MagicMock()
        good_conn.closed = 0
        cursor = MagicMock()
        cursor.description = [("col",)]
        cursor.fetchall.return_value = [(42,)]
        good_conn.cursor.return_value.__enter__.return_value = cursor
        new_pool = MagicMock()
        new_pool.getconn.return_value = good_conn

        database._pool = old_pool
        with patch.object(database.pool, "ThreadedConnectionPool", return_value=new_pool):
            res = database.execute_query("SELECT 42")

        self.assertEqual(res, [(42,)])
        old_pool.putconn.assert_called_once_with(broken_conn, close=True)
        old_pool.closeall.assert_called_once()
        new_pool.putconn.assert_called_once_with(good_conn)

    def test_operational_error_closes_conn_and_resets_pool(self):
        bad_conn = MagicMock()
        bad_conn.closed = 0
        cursor = MagicMock()
        cursor.execute.side_effect = psycopg2.OperationalError("connection timeout")
        bad_conn.cursor.return_value.__enter__.return_value = cursor

        p = MagicMock()
        p.getconn.return_value = bad_conn
        database._pool = p

        with self.assertRaises(database.DatabaseError):
            database.execute_query("SELECT 1")

        p.putconn.assert_called_once_with(bad_conn, close=True)
        p.closeall.assert_called_once()
        self.assertIsNone(database._pool)

    def test_syntax_error_keeps_pool_alive(self):
        conn = MagicMock()
        conn.closed = 0
        cursor = MagicMock()
        cursor.execute.side_effect = psycopg2.ProgrammingError("syntax error")
        conn.cursor.return_value.__enter__.return_value = cursor

        p = MagicMock()
        p.getconn.return_value = conn
        database._pool = p

        with self.assertRaises(database.DatabaseError):
            database.execute_query("BAD SQL")

        p.putconn.assert_called_once_with(conn)
        p.closeall.assert_not_called()
        self.assertIs(database._pool, p)


class TestReportsAndManager(unittest.TestCase):
    def test_load_doctors_handles_utf8_bom(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc_path = Path(tmp) / "doctors.txt"
            doc_path.write_text("Уланов\n\nСоколова\n", encoding="utf-8-sig")
            self.assertEqual(reports.load_doctors(doc_path), ["Уланов", "Соколова"])

    def test_generate_daily_report_creates_and_cleans_up_when_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            target_date = date(2026, 5, 10)
            with patch.object(reports, "REPORTS_DIR", tmp_dir), patch.object(
                reports, "load_doctors", return_value=["Уланов"]
            ):
                reports.generate_daily_report(
                    [{"patient_name": "ИВАНОВ И.И.", "comment": "Уланов / Черн", "is_repeat_plan": True}],
                    report_date=target_date,
                    subfolder="1RO",
                )
                out_file = tmp_dir / "1RO" / "2026" / "05" / "report_2026-05-10.csv"
                self.assertTrue(out_file.exists())
                content = out_file.read_text(encoding="utf-8-sig")
                self.assertIn("ИВАНОВ И.И. ②,Уланов", content)

                reports.generate_daily_report([], report_date=target_date, subfolder="1RO")
                self.assertFalse(out_file.exists())

    def test_custom_excel_sanitizes_period_str(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(reports, "REPORTS_DIR", Path(tmp)):
                path = reports.generate_custom_patient_excel_report([["A", "B"]], 1, "01.01/2026:bad*?")
            self.assertIsNotNone(path)
            self.assertTrue(path.exists())
            self.assertNotIn(":", path.name)
            self.assertNotIn("*", path.name)

    def test_collect_today_new_patients_deduplicates_and_uppercases(self):
        rm = report_manager.ReportManager(lambda ms, cb: None, {"COMPLETED": 4, "PLANNED": 1})
        today = date.today()

        def fake_exec(sql, params=()):
            if "WHERE tc.visitdate = %s" in sql:
                return [
                    ("иванов", "иван иванович", "1РО", 1, "Уланов", 1, 10, 10),
                    ("иванов", "иван иванович", "1РО", 1, "Уланов", 1, 10, 10),
                ]
            if "MIN(visitdate)" in sql:
                return [(10, today)]
            return []

        with patch.object(report_manager, "execute_query", side_effect=fake_exec):
            patients = rm.collect_today_new_patients()
        self.assertEqual(len(patients), 1)
        self.assertEqual(patients[0]["patient_name"], "ИВАНОВ И.И.")

    def test_get_report_text_for_bot_escapes_html(self):
        rm = report_manager.ReportManager(lambda ms, cb: None, {"COMPLETED": 4, "PLANNED": 1})
        with patch.object(rm, "generate_daily_reports"), patch.object(
            rm,
            "collect_today_new_patients",
            return_value=[{"patient_name": "ПЕТРОВ <X>", "comment": "A & B", "is_repeat_plan": True}],
        ):
            text = rm.get_report_text_for_bot()
        self.assertIn("ПЕТРОВ &lt;X&gt;", text)
        self.assertIn("A &amp; B", text)

    def test_schedule_reports_runs_once_per_slot_async(self):
        scheduled = []
        rm = report_manager.ReportManager(lambda ms, cb: scheduled.append(ms), {"COMPLETED": 4, "PLANNED": 1})
        t1 = datetime(2026, 12, 24, 14, 59, 5)
        t2 = datetime(2026, 12, 24, 14, 59, 25)
        done = threading.Event()

        with patch.object(report_manager, "datetime") as mock_dt, patch.object(
            rm, "_generate_daily_reports_impl", side_effect=lambda: done.set()
        ):
            mock_dt.now.side_effect = [t1, t2]
            rm.schedule_reports()
            rm.schedule_reports()
            self.assertTrue(done.wait(timeout=2.0))

        self.assertEqual(scheduled, [20000, 20000])


if __name__ == "__main__":
    unittest.main(verbosity=2)
