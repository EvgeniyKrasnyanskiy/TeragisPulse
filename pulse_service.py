"""
pulse_service.py — чистая бизнес-логика, форматирование и SQL-запросы для TeragisPulse.
Отделена от Tkinter-интерфейса для переиспользования и модульного тестирования.
"""

from datetime import datetime, date, timedelta
import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from database import execute_query, DatabaseError
from utils import get_formatted_date

logger = logging.getLogger(__name__)


def parse_date_safe(date_val: Any) -> Optional[date]:
    """Безопасное преобразование даты (datetime, date, YYYY-MM-DD str) в date."""
    if isinstance(date_val, datetime):
        return date_val.date()
    if isinstance(date_val, date):
        return date_val
    if isinstance(date_val, str):
        try:
            return datetime.strptime(date_val, '%Y-%m-%d').date()
        except ValueError as e:
            logger.warning(f"[TPulse] Ошибка парсинга даты: {date_val}, ошибка: {e}")
            return None
    return None


def format_fio_initials(surname: Optional[str], forename: Optional[str]) -> str:
    """Форматирует ФИО в вид 'ФАМИЛИЯ И.О.'."""
    f_parts = (forename or "").strip().split()
    initials = "".join(f"{p[0].upper()}." for p in f_parts if p)
    return f"{(surname or '').strip().upper()} {initials}".strip()


def format_doctor_short(note: Optional[str], series_name: Optional[str], empty_marker: str = "(-)") -> str:
    """Возвращает сокращенную фамилию врача в скобках (3 символа для 1РО, 4 для 2РО)."""
    limit = 4 if str(series_name or "").startswith('2') else 3
    doc_parts = (note or "").strip().split()
    if doc_parts:
        return f"({doc_parts[0].capitalize()[:limit]})"
    return empty_marker


def format_dose_display(val: float) -> str:
    """Форматирует значение дозы в Гр без лишних завершающих нулей."""
    s = f"{val:.2f}"
    if '.' in s:
        s = s.rstrip('0').rstrip('.')
    return f"{s} Гр"


def compute_running_doses(data: List[Tuple[Any, ...]]) -> Tuple[List[Tuple[float, float]], bool]:
    """Рассчитывает накопленные дозы по сериям и суммарно для календаря пациента."""
    running_doses: List[Tuple[float, float]] = []
    series_completed_counts: Dict[Any, int] = {}
    unique_series_ids = set()
    total_completed_dose = 0.0

    for row in data:
        if len(row) > 7 and row[7] is not None:
            unique_series_ids.add(row[7])

    for row in data:
        status_txt = str(row[3]) if row[3] else ""
        is_completed = any(x in status_txt.lower() for x in ["отлечено", "completed", "заверш"])

        series_id = row[7]
        totaldose = float(row[8]) if row[8] is not None else 0.0
        fractionsnumber = int(row[9]) if row[9] is not None else 0
        single_dose = totaldose / fractionsnumber if fractionsnumber > 0 else 0.0

        if is_completed:
            series_completed_counts[series_id] = series_completed_counts.get(series_id, 0) + 1
            total_completed_dose += single_dose

        current_series_dose = series_completed_counts.get(series_id, 0) * single_dose
        running_doses.append((current_series_dose, total_completed_dose))

    return running_doses, (len(unique_series_ids) > 1)


def compute_shift_end(
    raw_exp: Optional[float],
    remaining_count: int,
    avg_time_per_patient: int,
    now: Optional[datetime] = None,
) -> str:
    """Рассчитывает ориентировочное время окончания смены (HH:MM или '--:--')."""
    exp_val = float(raw_exp) if raw_exp is not None else 0.0
    exp_sec = exp_val / 10.0
    if exp_sec <= 0 and remaining_count <= 0:
        return "--:--"

    pauses_sec = max(0, remaining_count) * avg_time_per_patient * 60
    total_rem_sec = exp_sec + pauses_sec
    base_now = now or datetime.now()
    finish_dt = base_now + timedelta(seconds=total_rem_sec)
    return finish_dt.strftime("%H:%M")


def compute_exposure_summary(
    data: List[Tuple[Any, ...]],
    status_key: str,
    avg_time_per_patient: int = 7,
) -> str:
    """Возвращает строку суммарной экспозиции и времени с укладкой для окна клиентов."""
    total_p = len(data)
    raw_val = sum(float(row[8]) for row in data if len(row) > 8 and row[8] is not None)
    total_seconds = raw_val / 10.0

    total_minutes = round(total_seconds / 60)
    h = total_minutes // 60
    m = total_minutes % 60

    operator_info = ""
    if status_key == 'Planned' and total_p > 0:
        pauses_seconds = (total_p - 1) * avg_time_per_patient * 60
        op_total_minutes = round((total_seconds + pauses_seconds) / 60)
        op_h = op_total_minutes // 60
        op_m = op_total_minutes % 60
        operator_info = f"  (с укладкой ~{op_h:02d}:{op_m:02d})"

    return f"Сумма времени: {h:02d}:{m:02d}{operator_info}"


def fetch_duplicate_bookings(
    history_days: int,
    future_days: int,
    execute_query_fn: Callable = execute_query,
) -> Dict[date, int]:
    """Возвращает словарь {дата: количество_пациентов_с_дублями}."""
    query = '''
        SELECT 
            tc.visitdate::date,
            ts.patient_id,
            COUNT(*) as visit_count
        FROM tcalendar tc
        JOIN tseries ts ON tc.series_id = ts.series_id
        WHERE tc.visitdate BETWEEN 
            (CURRENT_DATE - CAST(%s AS INTEGER))
            AND (CURRENT_DATE + CAST(%s AS INTEGER))
        GROUP BY tc.visitdate::date, ts.patient_id
        HAVING COUNT(*) > 1
        ORDER BY tc.visitdate DESC;
    '''
    data = execute_query_fn(query, (int(history_days), int(future_days)))
    duplicate_dates: Dict[date, int] = {}
    if isinstance(data, list):
        for row in data:
            visit_date = parse_date_safe(row[0])
            if visit_date:
                duplicate_dates[visit_date] = duplicate_dates.get(visit_date, 0) + 1
    return duplicate_dates


def fetch_main_table_data(
    history_days: int,
    future_days: int,
    status_planned_id: int,
    status_completed_id: int,
    execute_query_fn: Callable = execute_query,
) -> List[Any]:
    """Загружает сводную таблицу пациентов по дням, статусам и отделениям."""
    h_days = int(history_days)
    f_days = int(future_days)
    query = '''
        WITH RECURSIVE dates AS (
            SELECT (CURRENT_DATE - CAST(%s AS INTEGER))::date AS visitdate
            UNION ALL
            SELECT (visitdate + 1)::date
            FROM dates
            WHERE visitdate < (CURRENT_DATE + CAST(%s AS INTEGER))::date
        )
        SELECT
            dates.visitdate,
            COALESCE(planned."1РО", 0), COALESCE(completed."1РО", 0), COALESCE(total."1РО", 0),
            COALESCE(planned."2РО", 0), COALESCE(completed."2РО", 0), COALESCE(total."2РО", 0),
            COALESCE(planned."Другое", 0), COALESCE(completed."Другое", 0), COALESCE(total."Другое", 0),
            COALESCE(planned."Всего", 0), COALESCE(completed."Всего", 0), COALESCE(total."Всего", 0)
        FROM dates
        LEFT JOIN (
            SELECT tc.visitdate,
                COUNT(DISTINCT CASE WHEN ts.name LIKE %s THEN tu.patient_id END) AS "1РО",
                COUNT(DISTINCT CASE WHEN ts.name LIKE %s THEN tu.patient_id END) AS "2РО",
                COUNT(DISTINCT CASE WHEN ts.name NOT LIKE %s AND ts.name NOT LIKE %s THEN tu.patient_id END) AS "Другое",
                COUNT(DISTINCT tu.patient_id) AS "Всего"
            FROM tcalendar tc
            JOIN tseries ts ON tc.series_id = ts.series_id
            JOIN tpatient tu ON ts.patient_id = tu.patient_id
            WHERE tc.visitdate BETWEEN (CURRENT_DATE - CAST(%s AS INTEGER)) AND (CURRENT_DATE + CAST(%s AS INTEGER))
              AND tc.calendar_status_id = %s
            GROUP BY tc.visitdate
        ) AS planned ON dates.visitdate = planned.visitdate
        LEFT JOIN (
            SELECT tc.visitdate,
                COUNT(DISTINCT CASE WHEN ts.name LIKE %s THEN tu.patient_id END) AS "1РО",
                COUNT(DISTINCT CASE WHEN ts.name LIKE %s THEN tu.patient_id END) AS "2РО",
                COUNT(DISTINCT CASE WHEN ts.name NOT LIKE %s AND ts.name NOT LIKE %s THEN tu.patient_id END) AS "Другое",
                COUNT(DISTINCT tu.patient_id) AS "Всего"
            FROM tcalendar tc
            JOIN tseries ts ON tc.series_id = ts.series_id
            JOIN tpatient tu ON ts.patient_id = tu.patient_id
            WHERE tc.visitdate BETWEEN (CURRENT_DATE - CAST(%s AS INTEGER)) AND (CURRENT_DATE + CAST(%s AS INTEGER))
              AND tc.calendar_status_id = %s
            GROUP BY tc.visitdate
        ) AS completed ON dates.visitdate = completed.visitdate
        LEFT JOIN (
            SELECT tc.visitdate,
                COUNT(DISTINCT CASE WHEN ts.name LIKE %s THEN tu.patient_id END) AS "1РО",
                COUNT(DISTINCT CASE WHEN ts.name LIKE %s THEN tu.patient_id END) AS "2РО",
                COUNT(DISTINCT CASE WHEN ts.name NOT LIKE %s AND ts.name NOT LIKE %s THEN tu.patient_id END) AS "Другое",
                COUNT(DISTINCT tu.patient_id) AS "Всего"
            FROM tcalendar tc
            JOIN tseries ts ON tc.series_id = ts.series_id
            JOIN tpatient tu ON ts.patient_id = tu.patient_id
            WHERE tc.visitdate BETWEEN (CURRENT_DATE - CAST(%s AS INTEGER)) AND (CURRENT_DATE + CAST(%s AS INTEGER))
            GROUP BY tc.visitdate
        ) AS total ON dates.visitdate = total.visitdate
        ORDER BY dates.visitdate DESC;
    '''
    params = (
        h_days, f_days,
        '1%', '2%', '1%', '2%', h_days, f_days, status_planned_id,
        '1%', '2%', '1%', '2%', h_days, f_days, status_completed_id,
        '1%', '2%', '1%', '2%', h_days, f_days,
    )
    return execute_query_fn(query, params)


def build_today_list_for_bot(
    target_date_str: Optional[str],
    status_planned_id: int,
    last_event_text: str = "",
    execute_query_fn: Callable = execute_query,
) -> Dict[str, str]:
    """Формирует список запланированных пациентов для Telegram-бота на сегодня или указанную дату (ДД.ММ)."""
    try:
        if target_date_str:
            current_year = datetime.now().year
            try:
                target_dt = datetime.strptime(f"{target_date_str}.{current_year}", "%d.%m.%Y")
            except ValueError:
                return {'list_text': "❌ Неверный формат даты. Используйте ДД.ММ", 'last_event': "Ошибка ввода"}
        else:
            target_dt = datetime.now()

        target_sql_str = target_dt.strftime('%Y-%m-%d')
        window_date = target_dt.date()

        query = '''
            SELECT tu.surname, tu.forename, ts.name, tcs.calendar_status_id,
                   tcs.name, ts.note, tu.patient_id, tc.series_id
            FROM tcalendar tc
            INNER JOIN tseries ts ON tc.series_id = ts.series_id
            INNER JOIN tpatient tu ON ts.patient_id = tu.patient_id
            INNER JOIN tcalendar_status tcs ON tc.calendar_status_id = tcs.calendar_status_id
            WHERE tc.visitdate = %s
              AND tc.calendar_status_id = %s
            ORDER BY tu.surname, tu.forename;
        '''
        try:
            data = execute_query_fn(query, (target_sql_str, status_planned_id))
        except DatabaseError:
            return {'list_text': "⚠️ Ошибка подключения к базе данных", 'last_event': "Проверьте сеть"}

        new_p_count, end_p_count = 0, 0
        lines = []
        total_p = len(data) if isinstance(data, list) else 0

        if total_p > 0:
            series_ids = list({int(row[7]) for row in data})
            patient_ids = list({int(row[6]) for row in data})

            placeholders_s = ','.join(['%s'] * len(series_ids))
            placeholders_p = ','.join(['%s'] * len(patient_ids))

            min_date_raw = execute_query_fn(
                f"SELECT series_id, CAST(MIN(visitdate) AS DATE) FROM tcalendar WHERE series_id IN ({placeholders_s}) GROUP BY series_id",
                tuple(series_ids)
            )
            last_ins_raw = execute_query_fn(
                f"SELECT series_id, CAST(MAX(visitdate) AS DATE) FROM tcalendar WHERE series_id IN ({placeholders_s}) AND calendar_status_id = %s GROUP BY series_id",
                tuple(series_ids) + (status_planned_id,)
            )
            first_ever_raw = execute_query_fn(
                f"SELECT patient_id, MIN(series_id) FROM tseries WHERE patient_id IN ({placeholders_p}) GROUP BY patient_id",
                tuple(patient_ids)
            )

            first_series_map = {int(r[0]): int(r[1]) for r in first_ever_raw} if isinstance(first_ever_raw, list) else {}
            first_dates = {int(r[0]): (r[1].date() if isinstance(r[1], datetime) else r[1]) for r in min_date_raw} if isinstance(min_date_raw, list) else {}
            last_dates = {int(r[0]): (r[1].date() if isinstance(r[1], datetime) else r[1]) for r in last_ins_raw} if isinstance(last_ins_raw, list) else {}

            for i, row in enumerate(data, 1):
                surname, forename, series_name, _, _, note, pid, sid = row
                display_name = format_fio_initials(surname, forename)

                emoji = ""
                is_start = (first_dates.get(sid) == window_date)
                is_end = (last_dates.get(sid) == window_date)

                if is_end:
                    emoji = "🏁"
                    end_p_count += 1
                elif is_start:
                    new_p_count += 1
                    emoji = "🆕②" if sid > first_series_map.get(pid, sid) else "🆕"

                doc_display = format_doctor_short(note, series_name, empty_marker="(-)")
                lines.append(f"{i}. {emoji}{display_name} {doc_display}")

            body = "\n".join(lines) + "\n"
        else:
            body = "Пациентов нет\n"

        header = f"📝 Список на {get_formatted_date(target_dt)}:\n"
        total_today_data = execute_query_fn(
            "SELECT COUNT(DISTINCT ts.patient_id) FROM tcalendar tc JOIN tseries ts ON tc.series_id = ts.series_id WHERE tc.visitdate = %s",
            (target_sql_str,)
        )
        total_today = total_today_data[0][0] if isinstance(total_today_data, list) and total_today_data else 0

        footer = f"Всего: {total_p} / +{new_p_count} / -{end_p_count} из {total_today}"
        return {
            'list_text': header + body + footer,
            'last_event': last_event_text if not target_date_str else "Запрос списка"
        }

    except Exception as e:
        logger.error(f"[TPulse] Критическая ошибка формирования списка: {e}")
        return {'list_text': f"⚠️ Ошибка: {e}", 'last_event': "Сбой"}
