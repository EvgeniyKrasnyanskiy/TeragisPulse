import os
import sys
import unittest
from datetime import date, datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_VENV_SITE = os.path.join(_ROOT, "venv", "Lib", "site-packages")
for _p in (_ROOT, _VENV_SITE):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)

import identification
import pulse_service
import teragis_pulse
import utils


class TestIdentificationAndUtils(unittest.TestCase):
    def test_del_initials_and_levenshtein(self):
        self.assertEqual(identification.del_initials("Иванов И.И."), "Иванов")
        self.assertEqual(identification.del_initials("Петров П. П."), "Петров")
        self.assertEqual(identification.levenshtein_distance("Уланов", "Уланов"), 0)
        self.assertEqual(identification.levenshtein_distance("Уланов", "Уланв"), 1)

    def test_fuzzy_match_tokens_and_surname(self):
        score = identification.fuzzy_match_tokens("иван пет", "Иванов Петр Сергеевич")
        self.assertGreater(score, 0.5)
        self.assertEqual(identification.match_doctor_surname("Уланов/Чернецкий", ["Уланов", "Соколова"]), "Уланов")
        self.assertEqual(identification.match_doctor_surname("", ["Уланов"]), "-")

    def test_identification_func_parses_note(self):
        doc, phys, lay, office = identification.identification_func("Уланов И.И. \\ Чернецкий\nна спине")
        self.assertIn("Уланов", doc)
        self.assertIn("Чернецкий", phys)
        self.assertEqual(lay, "На спине")
        self.assertEqual(office, "1")

        d2, p2, l2, o2 = identification.identification_func("")
        self.assertEqual((d2, p2, l2, o2), ('🧑‍⚕ —', '☢ —', '—', '0'))

    def test_utils_formatting(self):
        self.assertEqual(utils.get_formatted_date(date(2026, 12, 24)), "четверг (24.12)")
        self.assertEqual(utils.format_name_short("иванов Иван Иванович (Уланов)"), "Иванов И.И. (Уланов)")
        self.assertEqual(utils.format_name_short("Иванов И.И. (Ула)"), "Иванов И.И. (Ула)")
        self.assertEqual(utils.format_name_short("свободно"), "свободно")


class TestPulseServiceAndImportSafety(unittest.TestCase):
    def test_teragis_pulse_imports_without_locking(self):
        self.assertTrue(hasattr(teragis_pulse, "App"))
        self.assertIsNone(teragis_pulse._lock_f)

    def test_parse_date_safe_and_fio(self):
        self.assertEqual(pulse_service.parse_date_safe("2026-05-01"), date(2026, 5, 1))
        self.assertEqual(pulse_service.parse_date_safe(datetime(2026, 5, 1, 12, 0)), date(2026, 5, 1))
        self.assertIsNone(pulse_service.parse_date_safe("bad-date"))
        self.assertEqual(pulse_service.format_fio_initials("сидоров", "алексей петрович"), "СИДОРОВ А.П.")
        self.assertEqual(pulse_service.format_doctor_short("Соколова / Ф", "2РО"), "(Соко)")
        self.assertEqual(pulse_service.format_doctor_short("Уланов / Ф", "1РО"), "(Ула)")

    def test_running_doses_shift_end_and_exposure(self):
        rows = [
            (date(2026, 1, 1), "09:00", "1РО", "Отлечено", None, None, None, 10, 50.0, 25),
            (date(2026, 1, 2), "09:00", "2РО", "Completed", None, None, None, 20, None, None),
            (date(2026, 1, 3), "09:00", "1РО", "План", None, None, None, 10, 50.0, 25),
        ]
        doses, multi = pulse_service.compute_running_doses(rows)
        self.assertTrue(multi)
        self.assertEqual(doses, [(2.0, 2.0), (0.0, 2.0), (2.0, 2.0)])

        now = datetime(2026, 1, 1, 10, 0, 0)
        self.assertEqual(pulse_service.compute_shift_end(None, 0, 7, now=now), "--:--")
        self.assertEqual(pulse_service.compute_shift_end(600, 1, 7, now=now), "10:08")
        self.assertEqual(
            pulse_service.compute_exposure_summary([(0, 0, 0, 0, 0, 0, 0, 0, 6000)], "Planned", 7),
            "Сумма времени: 00:10  (с укладкой ~00:10)",
        )

    def test_build_today_list_for_bot(self):
        today = date.today()

        def fake_exec(sql, params=()):
            if "ORDER BY tu.surname" in sql:
                return [("иванов", None, "1РО", 1, "План", "Уланов/Черн", 5, 50)]
            if "CAST(MIN(visitdate)" in sql:
                return [(50, today)]
            if "CAST(MAX(visitdate)" in sql:
                return [(50, today)]
            if "MIN(series_id)" in sql:
                return [(5, 50)]
            if "COUNT(DISTINCT ts.patient_id)" in sql:
                return [(1,)]
            return []

        res = pulse_service.build_today_list_for_bot(None, 1, "OK", execute_query_fn=fake_exec)
        self.assertIn("1. 🏁ИВАНОВ (Ула)", res["list_text"])
        self.assertIn("Всего: 1 / +0 / -1 из 1", res["list_text"])

        bad_date = pulse_service.build_today_list_for_bot("99.99", 1, "", execute_query_fn=fake_exec)
        self.assertIn("Неверный формат даты", bad_date["list_text"])

    def test_fetch_duplicate_bookings_and_main_table(self):
        calls = []

        def fake_exec(sql, params=()):
            calls.append((sql, params))
            return [(date(2026, 5, 1), 10, 2)]

        dups = pulse_service.fetch_duplicate_bookings(10, 10, execute_query_fn=fake_exec)
        self.assertEqual(dups, {date(2026, 5, 1): 1})
        self.assertEqual(calls[0][1], (10, 10))

        pulse_service.fetch_main_table_data(10, 10, 1, 4, execute_query_fn=fake_exec)
        sql_main, params_main = calls[1]
        self.assertEqual(len(params_main), 22)
        self.assertEqual(sql_main.count("%s"), len(params_main))


if __name__ == "__main__":
    unittest.main(verbosity=2)
