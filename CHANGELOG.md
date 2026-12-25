# Changelog

Все заметные изменения в проекте **TeragisPulse** документируются в этом файле.

## [Unreleased]

### Added
- Модуль `win32_clipboard.py` для атомарной записи в буфер обмена Windows (`CF_UNICODETEXT`, `CF_TEXT` в `cp1251` и `CF_LOCALE = 0x0419` ru-RU) для корректной вставки кириллицы через TightVNC.
- Определение фактического конца смены по времени последнего отпуска лечебного пучка (`tfraction_part.insert_tms`) в `pulse_service.py` (`fetch_last_beam_time`, `evaluate_shift_status`) с мгновенным обновлением статуса в Telegram и настройкой порога `shift_idle_minutes` в `config.ini`.
- Кнопка ручного обновления `↻` (`F5`), компактное окно `⚙ Размеры` с сохранением `col_width`/`row_height` в `config.ini` (`save_table_dimensions_to_config`), опция `start_minimized`, курсор `hand2` и подсветка при наведении во всех таблицах (главная, «Клиенты», «Календарь пациента»).
- Защита `sys.stdout`/`sys.stderr` при запуске через `pythonw.exe` без консоли и надёжный запуск в `start_TeragisPulse.bat`.
- Модуль `pulse_service.py` с чистой бизнес-логикой, расчётами (накопленная доза, время смены, экспозиция) и параметризованными SQL-выборками.
- Набор модульных тестов в `tests/` (`unittest`, 28 тестов без необходимости живого подключения к PostgreSQL/Telegram).
- Потокобезопасный сброс суточного состояния ботов `reset_daily_state()` и поддержка редактирования сообщений по ссылкам `t.me/...` в команде `/edit`.
- Разбивка длинных HTML-сообщений на части (`_send_long_html`) в `tg_bot_ws_cmd.py`.

### Fixed
- **БД и потоки (`database.py`, `teragis_pulse.py`, `report_manager.py`)**:
  - Закрытие старого пула через `closeall()` при сбросе и устранение повторного `putconn()` в `database.py`.
  - Перевод всех обновлений Tkinter (`_set_db_status`, `on_treatment_label`, `shift_end_label`, курсор ожидания) в главный поток через `_ui_call()`.
  - Защита от наслоения потоков в `update_on_treatment_label` и `update_data`, дебаунс слайдеров таблицы, асинхронная загрузка окна клиентов, календаря пациента и автоотчётов.
  - Исправлен `watchdog`, ранее завершавший приложение (`os._exit(0)`) при выходе ПК из сна.
  - Исправлено чтение ключей `[table_clients]` (`max_chars_fio`, `max_chars_comment`), fallback на секцию `[postgresql]` и закрытие соединения в `_db_listener_worker`, а также защита от `NULL`/0 доз и фракций.
- **Telegram-боты и отчёты (`tg_bot_ws.py`, `tg_bot_ws_cmd.py`, `tg_bot_xr.py`, `report_manager.py`, `reports.py`)**:
  - Добавлено экранирование `html.escape()` для всех имён и комментариев при `parse_mode='html'`.
  - Устранена перезапись дневных CSV-отчётов отфильтрованными данными при двойном клике по ячейкам таблицы.
  - Устранена утечка фоновой задачи `_cleanup_task` при реконнекте, блокировка GUI в `toggle()`/`stop()`, принудительное удаление `bot_session.session` на старте и падения `/excel` и `/patient_info` на `NULL`-полях.
  - Убран N+1 запрос в `patient_info_handler`, добавлена SQL `ILIKE` предварительная фильтрация при поиске пациентов, исправлена гонка смены суток.
  - В `tg_bot_xr.py` убран дублирующий запуск `xray.exe`, добавлено логирование ошибок API и фиксация даты только при успешной отправке.
- **Менеджеры и инфраструктура (`translit_manager.py`, `alarm_manager.py`, `proxy_manager.py`, скрипты)**:
  - В `TranslitManager` устранено залипание `Shift` при эмуляции `Ctrl+A/C/V`, добавлено восстановление буфера обмена и безопасный fallback при отсутствии `pynput`/`pyperclip`.
  - В `AlarmManager` защищён таймер автосброса поколением будильника и предотвращено дублирование диалоговых окон.
  - В `ProxyManager` исправлены пути относительно `__file__`, убран `shell=True`, добавлено аккуратное завершение процесса.
  - Исправлены `start_TeragisPulse.bat`, `start_TeragisPulse.cmd` и `requirements.txt` (добавлен `requests`); удалён устаревший `instruction.txt`.

### Changed
- Вынесена единая логика нечёткого сопоставления (Левенштейн) и поиска фамилии врача в `identification.py`.
- Запуск `ensure_single_instance()` перенесён из уровня импорта в `main()` в `teragis_pulse.py`.
