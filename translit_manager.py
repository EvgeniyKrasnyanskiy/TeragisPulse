import time
import threading
import re
import logging

try:
    import pyperclip
except ImportError:
    pyperclip = None

try:
    from pynput import mouse, keyboard
except ImportError:
    mouse = None
    keyboard = None

logger = logging.getLogger('TPulse.Translit')

class TranslitManager:
    """
    Класс для управления фоновой транслитерацией во внешних окнах.
    Слушает глобальное сочетание Shift + ЛКМ.
    """
    
    # Таблица обратной замены (Latin -> Cyrillic) ГОСТ 7.79-2000 (Система Б)
    # Порядок важен: от длинных к коротким
    REVERSE_MAP = [
        ('shh', 'Щ'),
        ('sh', 'Ш'),
        ('ch', 'Ч'),
        ('zh', 'Ж'),
        ('jo', 'Ё'),
        ('yu', 'Ю'),
        ('ya', 'Я'),
        ('eh', 'Э'),
        ('a', 'А'), ('b', 'Б'), ('v', 'В'), ('g', 'Г'), ('d', 'Д'),
        ('e', 'Е'), ('z', 'З'), ('i', 'И'), ('j', 'Й'), ('k', 'К'),
        ('l', 'Л'), ('m', 'М'), ('n', 'Н'), ('o', 'О'), ('p', 'П'),
        ('r', 'Р'), ('s', 'С'), ('t', 'Т'), ('u', 'У'), ('f', 'Ф'),
        ('x', 'Х'), ('c', 'Ц'), ('y', 'Ы'), ("'", 'Ь'), ('`', 'Ь'), ('"', 'Ъ')
    ]
    _COMPILED_MAP = [
        (re.compile(re.escape(lat), re.IGNORECASE), cyr)
        for lat, cyr in REVERSE_MAP
    ]

    def __init__(self):
        self.enabled = False
        self.is_shift_pressed = False
        self.mouse_listener = None
        self.kb_listener = None
        self.kb_controller = keyboard.Controller() if keyboard is not None else None
        self._stop_event = threading.Event()
        self._processing_lock = threading.Lock()

    def start(self):
        """Запуск слушателей в фоновом режиме."""
        if self.enabled:
            return

        if pyperclip is None or mouse is None or keyboard is None or self.kb_controller is None:
            logger.warning("[Translit] Модули pynput/pyperclip не установлены, служба недоступна")
            return
        
        self.enabled = True
        self.is_shift_pressed = False
        self._stop_event.clear()
        
        # Слушатель клавиатуры (для отслеживания Shift)
        self.kb_listener = keyboard.Listener(
            on_press=self._on_key_press,
            on_release=self._on_key_release
        )
        self.kb_listener.start()
        
        # Слушатель мыши (для перехвата ЛКМ)
        self.mouse_listener = mouse.Listener(on_click=self._on_mouse_click)
        self.mouse_listener.start()
        
        logger.info("[Translit] Фоновая служба запущена")

    def stop(self):
        """Остановка слушателей."""
        self.enabled = False
        self.is_shift_pressed = False
        self._stop_event.set()
        if self.kb_listener:
            self.kb_listener.stop()
            self.kb_listener = None
        if self.mouse_listener:
            self.mouse_listener.stop()
            self.mouse_listener = None
        logger.info("[Translit] Фоновая служба остановлена")

    def _on_key_press(self, key):
        if keyboard is not None and key in (keyboard.Key.shift, keyboard.Key.shift_r, keyboard.Key.shift_l):
            self.is_shift_pressed = True

    def _on_key_release(self, key):
        if keyboard is not None and key in (keyboard.Key.shift, keyboard.Key.shift_r, keyboard.Key.shift_l):
            self.is_shift_pressed = False

    def _on_mouse_click(self, x, y, button, pressed):
        if mouse is not None and pressed and button == mouse.Button.left and self.is_shift_pressed and self.enabled:
            # Запускаем обработку в отдельном потоке, чтобы не блокировать слушателя
            threading.Thread(target=self._process_translit, daemon=True).start()

    def _process_translit(self):
        """Основная логика захвата и преобразования текста."""
        if not self._processing_lock.acquire(blocking=False):
            return
        try:
            if pyperclip is None or keyboard is None or self.kb_controller is None:
                return

            # 1. Даем время системе обработать фокус и ждём отпускания Shift (до 0.5 сек)
            time.sleep(0.08)
            wait_deadline = time.monotonic() + 0.5
            while self.is_shift_pressed and time.monotonic() < wait_deadline:
                if self._stop_event.is_set():
                    return
                time.sleep(0.02)

            # Принудительно отпускаем Shift, чтобы Ctrl+A/C/V не превратились в Ctrl+Shift+...
            for shift_key in (keyboard.Key.shift, keyboard.Key.shift_l, keyboard.Key.shift_r):
                try:
                    self.kb_controller.release(shift_key)
                except Exception:
                    pass

            # 2. Сохраняем текущий буфер обмена, выделяем всё (Ctrl+A) и копируем (Ctrl+C)
            try:
                prev_clipboard = pyperclip.paste()
            except Exception:
                prev_clipboard = ""

            VK_A, VK_C, VK_V = 65, 67, 86

            pyperclip.copy("")
            with self.kb_controller.pressed(keyboard.Key.ctrl):
                self.kb_controller.press(keyboard.KeyCode.from_vk(VK_A))
                self.kb_controller.release(keyboard.KeyCode.from_vk(VK_A))
                time.sleep(0.05)
                self.kb_controller.press(keyboard.KeyCode.from_vk(VK_C))
                self.kb_controller.release(keyboard.KeyCode.from_vk(VK_C))

            # 3. Ждем наполнения буфера
            time.sleep(0.15)
            original_text = pyperclip.paste()

            if not original_text or not original_text.strip() or not self._is_translit_needed(original_text):
                if prev_clipboard:
                    try:
                        pyperclip.copy(prev_clipboard)
                    except Exception:
                        pass
                return

            # 5. Преобразование
            converted_text = self._apply_reverse_translit(original_text)

            # 6. Вставляем обратно (Ctrl+V)
            pyperclip.copy(converted_text.upper())
            with self.kb_controller.pressed(keyboard.Key.ctrl):
                self.kb_controller.press(keyboard.KeyCode.from_vk(VK_V))
                self.kb_controller.release(keyboard.KeyCode.from_vk(VK_V))

            logger.debug(f"[Translit] Преобразовано: {original_text[:20]}... -> {converted_text[:20]}...")

        except Exception as e:
            logger.error(f"[Translit] Ошибка при обработке: {e}")
        finally:
            self._processing_lock.release()

    def _is_translit_needed(self, text):
        """
        Проверяет первые 1-2 слова на наличие латиницы.
        Если кириллица уже есть в первых словах - игнорируем.
        """
        words = text.strip().split()[:2]
        if not words:
            return False
            
        has_latin = False
        for word in words:
            # Если есть хоть одна кириллическая буква - это не транслит (или уже переведено)
            if re.search('[а-яА-ЯёЁ]', word):
                return False
            if re.search('[a-zA-Z]', word):
                has_latin = True
        
        return has_latin

    def _apply_reverse_translit(self, text):
        """Применяет маппинг ГОСТ 7.79-2000 Б (Latin -> Cyrillic)."""
        result = text
        for pattern, cyr in self._COMPILED_MAP:
            result = pattern.sub(cyr, result)
        return result
