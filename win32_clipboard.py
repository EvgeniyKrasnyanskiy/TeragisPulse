"""
win32_clipboard.py — атомарная запись текста в буфер обмена Windows через Win32 API.
Записывает CF_UNICODETEXT, CF_TEXT (cp1251) и CF_LOCALE (0x0419 ru-RU) за одно открытие буфера,
чтобы клиенты вроде TightVNC не получали промежуточные события и не искажали кириллицу при раскладке EN.
"""

import ctypes
from ctypes import wintypes
import logging
import os
import struct
import time

logger = logging.getLogger(__name__)

CF_TEXT = 1
CF_UNICODETEXT = 13
CF_LOCALE = 16
GMEM_MOVEABLE = 0x0002
RU_RU_LCID = 0x0419


def _alloc_and_copy(kernel32, data: bytes):
    """Выделяет GMEM_MOVEABLE память и копирует в неё байты."""
    h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not h_mem:
        return None
    ptr = kernel32.GlobalLock(h_mem)
    if not ptr:
        kernel32.GlobalFree(h_mem)
        return None
    try:
        ctypes.memmove(ptr, data, len(data))
    finally:
        kernel32.GlobalUnlock(h_mem)
    return h_mem


def copy_text_win32(text: str, retries: int = 5, retry_delay: float = 0.015) -> bool:
    """Атомарно кладёт строку в буфер обмена Windows с русской локалью CF_LOCALE."""
    if os.name != "nt" or not hasattr(ctypes, "windll"):
        return False

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    opened = False
    for _ in range(max(1, retries)):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(retry_delay)

    if not opened:
        return False

    try:
        if not user32.EmptyClipboard():
            return False

        payloads = (
            (CF_UNICODETEXT, text.encode("utf-16-le") + b"\x00\x00"),
            (CF_TEXT, text.encode("cp1251", errors="replace") + b"\x00"),
            (CF_LOCALE, struct.pack("<I", RU_RU_LCID)),
        )

        for fmt, raw in payloads:
            h_mem = _alloc_and_copy(kernel32, raw)
            if not h_mem:
                return False
            if not user32.SetClipboardData(fmt, h_mem):
                kernel32.GlobalFree(h_mem)
                return False
        return True
    except Exception as e:
        logger.debug(f"[Clipboard] Win32 clipboard error: {e}")
        return False
    finally:
        user32.CloseClipboard()
