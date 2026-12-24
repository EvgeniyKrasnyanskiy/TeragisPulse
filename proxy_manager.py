import os
import subprocess
import psutil
import logging
from typing import Optional

logger = logging.getLogger(__name__)

class ProxyManager:
    """Управление внешними прокси-процессами (Xray, MTProto)."""

    def __init__(self, use_ws: bool):
        self.use_ws = use_ws
        if use_ws:
            self.proxy_exe = "xmtproto.exe"
            self.proxy_folder = "xmtproto"
        else:
            self.proxy_exe = "xray.exe"
            self.proxy_folder = "xray"

        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.proxy_dir = os.path.join(base_dir, self.proxy_folder)
        self.proxy_path = os.path.join(self.proxy_dir, self.proxy_exe)
        self._process: Optional[subprocess.Popen] = None

    def start(self) -> None:
        """Запуск прокси-клиента с проверкой, не запущен ли он уже."""
        if not os.path.exists(self.proxy_path):
            logger.warning(f"[ProxyManager] Файл прокси не найден: {self.proxy_path}")
            return

        try:
            # Проверяем, запущен ли процесс с таким именем
            is_running = any(proc.name() == self.proxy_exe for proc in psutil.process_iter(['name']))
            
            if is_running:
                logger.info(f"[ProxyManager] {self.proxy_exe} уже запущен.")
                return

            cmd = [self.proxy_path]
            if not self.use_ws:
                xray_cfg = os.path.join(self.proxy_dir, "config.json")
                if os.path.exists(xray_cfg):
                    cmd.extend(["-c", xray_cfg])

            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            self._process = subprocess.Popen(
                cmd,
                cwd=self.proxy_dir,
                creationflags=creationflags
            )
            logger.info(f"[ProxyManager] Прокси {self.proxy_exe} успешно запущен")
            
        except Exception as e:
            logger.error(f"[ProxyManager] Ошибка при запуске {self.proxy_exe}: {e}")

    def stop(self) -> None:
        """Корректное завершение запущенного прокси-процесса."""
        try:
            if self._process is not None and self._process.poll() is None:
                self._process.terminate()
                try:
                    self._process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._process.kill()
                self._process = None
                logger.info(f"[ProxyManager] Прокси {self.proxy_exe} остановлен")
                return

            if os.name == "nt":
                creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.run(
                    ["taskkill", "/f", "/im", self.proxy_exe, "/fi", "STATUS eq RUNNING"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creationflags,
                )
            logger.info(f"[ProxyManager] Прокси {self.proxy_exe} остановлен")
        except Exception as e:
            logger.debug(f"[ProxyManager] Ошибка при остановке прокси: {e}")
