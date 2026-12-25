import asyncio
import configparser
import os
import sys
import unittest
from datetime import date, datetime
from unittest.mock import AsyncMock, MagicMock, patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VENV_SITE = os.path.join(_ROOT, "venv", "Lib", "site-packages")
for _p in (_ROOT, _VENV_SITE):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

if "requests" not in sys.modules:
    sys.modules["requests"] = MagicMock()

import alarm_manager
import proxy_manager
import tg_bot_ws
import tg_bot_ws_cmd
import tg_bot_xr
import translit_manager


class TestBots(unittest.TestCase):
    def test_ws_build_message_escapes_html(self):
        cfg = configparser.ConfigParser()
        bot = tg_bot_ws.TelegramBot(cfg)
        bot._last_event = "Alert <tag> & info"
        bot.set_on_treatment("Иванов <A> (A&B)")
        msg = bot._build_message({"list_text": "1. Петров <script>"})
        self.assertIn("1. Петров &lt;script&gt;", msg)
        self.assertIn("Alert &lt;tag&gt; &amp; info", msg)
        self.assertIn("Иванов &lt;. (A&amp;B)", msg)

    def test_ws_reset_daily_state_and_routing(self):
        cfg = configparser.ConfigParser()
        cfg["telegram"] = {"channel_id_test": "-100999"}
        bot = tg_bot_ws.TelegramBot(cfg)
        bot.channel_1ro = "-1001"
        bot.channel_2ro = "-1002"
        bot._last_msg_id = 55
        bot._last_msg_date = "23.12"
        bot._last_text = "abc"
        bot._last_was_empty = True

        with patch.object(bot, "_delete_persisted_file") as del_mock:
            bot.reset_daily_state()
        self.assertIsNone(bot._last_msg_id)
        self.assertIsNone(bot._last_msg_date)
        self.assertEqual(bot._last_text, "")
        self.assertFalse(bot._last_was_empty)
        self.assertEqual(del_mock.call_count, 2)

        bot.client = MagicMock()
        bot.client.send_message = AsyncMock()
        asyncio.run(bot._async_db_notification_send("hi", "0", "unknown"))
        self.assertEqual(bot.client.send_message.await_count, 2)
        bot.client.send_message.reset_mock()
        asyncio.run(bot._async_db_notification_send("hi", "1", "test_plan"))
        bot.client.send_message.assert_awaited_once_with(-100999, "hi", parse_mode="html")

    def test_cmd_edit_reply_link_and_invalid(self):
        client = MagicMock()
        client.edit_message = AsyncMock()
        cmd = tg_bot_ws_cmd.BotCommands(client, ["1"], lambda d=None: "", lambda d: "")

        ev_link = MagicMock()
        ev_link.is_reply = False
        ev_link.message.message = "/edit https://t.me/c/777/88 Updated"
        ev_link.respond = AsyncMock()
        ev_link.delete = AsyncMock()
        asyncio.run(cmd.edit_handler(ev_link))
        client.edit_message.assert_awaited_once_with(-100777, 88, "Updated", parse_mode="html")

        ev_bad = MagicMock()
        ev_bad.is_reply = False
        ev_bad.message.message = "/edit bad args"
        ev_bad.respond = AsyncMock()
        ev_bad.delete = AsyncMock()
        asyncio.run(cmd.edit_handler(ev_bad))
        ev_bad.respond.assert_awaited_once()

    def test_cmd_excel_and_patient_info_handle_nulls_and_long_messages(self):
        client = MagicMock()
        client.send_file = AsyncMock()
        cmd = tg_bot_ws_cmd.BotCommands(client, ["1"], lambda d=None: "", lambda d: "")

        # /excel with NULL doses
        ev_excel = MagicMock()
        ev_excel.chat_id = 123
        ev_excel.message.message = "/excel 1 05.05.2026"
        ev_excel.respond = AsyncMock()
        ev_excel.delete = AsyncMock()

        def fake_excel_sql(sql, params=()):
            if "WITH patient_course_stats" in sql:
                return [
                    ("05.05.2026", 1, "Иванов И.", "01.01.1980", "М", "1РО", "Уланов", None, None, 2, None, "01.05.2026", "05.05.2026")
                ]
            if "FROM tseries WHERE patient_id IN" in sql:
                return [(1, "1РО", "Уланов/Черн")]
            return []

        cmd.execute_query = fake_excel_sql
        with patch("reports.generate_custom_patient_excel_report", return_value=None) as gen_mock:
            asyncio.run(cmd.report_list_handler(ev_excel))
        gen_mock.assert_called_once()
        rows_arg = gen_mock.call_args[0][0]
        self.assertIn("0 / 0.0", rows_arg[1])

        # /patient_info with NULL dose and batch query
        ev_info = MagicMock()
        ev_info.message.message = "/patient_10"
        ev_info.respond = AsyncMock()
        ev_info.delete = AsyncMock()

        def fake_info_sql(sql, params=()):
            if "FROM tpatient" in sql:
                return [(10, "Петров <X>", "Петр", "", date(1985, 2, 2), "male", "ID<1>")]
            if "FROM tseries" in sql and "WHERE patient_id" in sql:
                return [(101, "1РО<plan>", None, 10, "Уланов & Ко", datetime(2026, 1, 2), 1)]
            if "GROUP BY series_id" in sql:
                return [(101, date(2026, 1, 3), date(2026, 1, 5), 3)]
            return []

        cmd.execute_query = fake_info_sql
        asyncio.run(cmd.patient_info_handler(ev_info))
        msg_out = ev_info.respond.call_args[0][0]
        self.assertIn("0.0 Гр из 0.0 Гр", msg_out)
        self.assertIn("ПЕТРОВ &lt;X&gt;", msg_out)
        self.assertIn("Уланов &amp; Ко", msg_out)

        # _send_long_html chunks long texts
        ev_long = MagicMock()
        ev_long.respond = AsyncMock()
        long_text = "\n\n".join([f"Block {i} " + ("x" * 100) for i in range(10)])
        asyncio.run(cmd._send_long_html(ev_long, long_text, max_len=300))
        self.assertGreater(ev_long.respond.await_count, 1)

    def test_xr_bot_tracks_failures_and_date(self):
        cfg = configparser.ConfigParser()
        cfg["telegram"] = {"bot_token": "tok", "admin_ids": "123"}
        bot = tg_bot_xr.TelegramBot(cfg)
        with patch.object(bot, "_send", return_value=None):
            bot._push_update("list")
        self.assertIsNone(bot._last_msg_date)
        self.assertEqual(bot._failures, 1)

        with patch.object(bot, "_send", return_value=77):
            bot._push_update("list")
        self.assertIsNotNone(bot._last_msg_date)
        self.assertEqual(bot._failures, 0)

        bot.set_shift_end("18:12 (завершена)", force_update=True)
        self.assertTrue(bot._force_push_requested)

    def test_ws_set_shift_end_force_update(self):
        cfg = configparser.ConfigParser()
        bot = tg_bot_ws.TelegramBot(cfg)
        bot._enabled = True
        bot._loop = MagicMock()
        bot._connection_state = "connected"
        with patch("asyncio.run_coroutine_threadsafe") as rct_mock, patch.object(
            bot, "_update_cycle", new=MagicMock(return_value="coro")
        ) as upd_mock:
            bot.set_shift_end("18:12 (завершена)", force_update=True)
        upd_mock.assert_called_once_with(force=True)
        rct_mock.assert_called_once()

    def test_managers_translit_alarm_proxy(self):
        tm = translit_manager.TranslitManager()
        self.assertTrue(tm._is_translit_needed("Petrov"))
        self.assertFalse(tm._is_translit_needed("Петров"))
        self.assertEqual(tm._apply_reverse_translit("Shhukin").upper(), "ЩУКИН")
        self.assertEqual(tm._apply_reverse_translit("Yuzhnaya").upper(), "ЮЖНАЯ")

        lbl = MagicMock()
        am = alarm_manager.AlarmManager(lbl, lambda ms, cb: None)
        am.alarm_time = MagicMock()
        am._alarm_generation = 1
        am._alarm_generation = 2
        am._reset_alarm(generation=1)
        self.assertIsNotNone(am.alarm_time)
        am._reset_alarm(generation=2)
        self.assertIsNone(am.alarm_time)

        pm = proxy_manager.ProxyManager(use_ws=False)
        with patch("os.path.exists", return_value=True), patch(
            "psutil.process_iter", return_value=[]
        ), patch("subprocess.Popen") as popen_mock:
            pm.start()
        cmd = popen_mock.call_args[0][0]
        self.assertIn("-c", cmd)
        self.assertNotIn("shell", popen_mock.call_args[1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
