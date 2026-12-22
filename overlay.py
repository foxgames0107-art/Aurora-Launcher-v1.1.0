"""
Aurora Overlay — панель поверх игры (как оверлей NVIDIA), открывается глобальной горячей клавишей.

  • плеер: управляет тем, что играет в системе (YouTube/любой браузер, Яндекс Музыка, Spotify …)
    через Windows Media Transport Controls; ▾ — выбор источника; 📌 — закрепить мини-плеер на окне игры
  • таймер / секундомер  • напоминания (добавляет сам пользователь; всплывают поверх игры)
  • заметки по игре  • статистика (время в игре, CPU/RAM), скриншот, напоминание о перерыве

Зависимости: только PySide6. Для названия трека и обложки в плеере нужен ещё `winsdk`
(pip install winsdk); без него кнопки плеера всё равно работают через медиа-клавиши Windows.

Fn как отдельную клавишу Windows не видит (её обрабатывает прошивка клавиатуры), поэтому по умолчанию
горячая клавиша Alt+A; в ⚙ панели можно выбрать другую. Оверлей работает поверх игр в режиме
«окно без рамки» (borderless); поверх эксклюзивного полноэкранного режима Windows ничего рисовать не даёт.
"""
from __future__ import annotations

import asyncio
import base64
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import uuid
from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QObject, QParallelAnimationGroup, QPoint, QPointF, QPropertyAnimation,
                            QRect, QRectF, QSize, Qt, QTimer, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QGuiApplication, QIcon, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QHBoxLayout, QScrollArea, QSpinBox, QStackedWidget, QTimeEdit, QVBoxLayout, QWidget)
import i18n
from i18n import QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, tr

IS_WIN = sys.platform.startswith("win")
try:
    from scripting import TEMPLATES, ScriptManager, scripts_dir
    SCRIPTS_OK = True
except Exception as _ex:                          # noqa: BLE001
    SCRIPTS_OK = False
    print("[scripts] недоступны:", _ex)
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
LOG_PATH = Path(tempfile.gettempdir()) / "AuroraLauncher" / "overlay.log"


def olog(msg: str):
    """Лог оверлея: %TEMP%\\AuroraLauncher\\overlay.log — если что-то не работает, пришли этот файл."""
    line = f"{datetime.now():%H:%M:%S} {msg}"
    try:
        print("[overlay]", msg)
    except Exception:                              # noqa: BLE001
        pass
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        if LOG_PATH.exists() and LOG_PATH.stat().st_size > 400_000:
            LOG_PATH.write_text("", encoding="utf-8")
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


HOTKEY_PRESETS = ["Alt+A", "Ctrl+Alt+A", "Ctrl+Shift+A", "Alt+Z", "Alt+O", "F9"]
BREAK_OPTIONS = [0, 30, 45, 60, 90]
ACCENT = QColor(139, 124, 255)


def fmt_time(sec: float, always_h: bool = False) -> str:
    sec = max(0, int(sec))
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if (h or always_h) else f"{m:02d}:{s:02d}"


# ───────────────────────────── значки ─────────────────────────────

def glyph(kind: str, size: int = 20, color: QColor | str = "#ffffff") -> QPixmap:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(size / 24.0, size / 24.0)
    col = QColor(color)
    p.setPen(Qt.NoPen)
    p.setBrush(col)

    def poly(*pts):
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))

    def stroke(w=2.2):
        p.setPen(QPen(col, w, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)

    if kind == "play":
        poly((8, 5), (19.5, 12), (8, 19))
    elif kind == "pause":
        p.drawRoundedRect(QRectF(6.5, 5, 4, 14), 1.2, 1.2)
        p.drawRoundedRect(QRectF(13.5, 5, 4, 14), 1.2, 1.2)
    elif kind == "prev":
        p.drawRoundedRect(QRectF(5, 5, 2.6, 14), 1.1, 1.1)
        poly((19, 5), (9, 12), (19, 19))
    elif kind == "next":
        p.drawRoundedRect(QRectF(16.4, 5, 2.6, 14), 1.1, 1.1)
        poly((5, 5), (15, 12), (5, 19))
    elif kind == "chevron":
        stroke(2.6)
        p.drawPolyline(QPolygonF([QPointF(6, 9), QPointF(12, 15), QPointF(18, 9)]))
    elif kind == "pin":
        poly((9, 3), (15, 3), (14.2, 10), (17.5, 13.5), (6.5, 13.5), (9.8, 10))
        stroke(2.0)
        p.drawLine(QPointF(12, 13.5), QPointF(12, 21))
    elif kind in ("vol_up", "vol_down", "mute"):
        poly((3.5, 9.5), (7.5, 9.5), (12.5, 5), (12.5, 19), (7.5, 14.5), (3.5, 14.5))
        stroke(1.9)
        if kind == "vol_up":
            p.drawArc(QRectF(10, 7.5, 8, 9), -60 * 16, 120 * 16)
            p.drawArc(QRectF(8, 4.5, 14, 15), -55 * 16, 110 * 16)
        elif kind == "vol_down":
            p.drawArc(QRectF(10, 7.5, 8, 9), -60 * 16, 120 * 16)
        else:
            p.drawLine(QPointF(15.5, 9.5), QPointF(21, 14.5))
            p.drawLine(QPointF(21, 9.5), QPointF(15.5, 14.5))
    elif kind == "camera":
        stroke(1.9)
        p.drawRoundedRect(QRectF(3, 7.5, 18, 12), 3, 3)
        p.drawEllipse(QPointF(12, 13.5), 3.4, 3.4)
        p.drawLine(QPointF(8.5, 7.5), QPointF(9.7, 5))
        p.drawLine(QPointF(9.7, 5), QPointF(14.3, 5))
        p.drawLine(QPointF(14.3, 5), QPointF(15.5, 7.5))
    elif kind == "close":
        stroke(2.4)
        p.drawLine(QPointF(6, 6), QPointF(18, 18))
        p.drawLine(QPointF(18, 6), QPointF(6, 18))
    elif kind == "plus":
        stroke(2.6)
        p.drawLine(QPointF(12, 5), QPointF(12, 19))
        p.drawLine(QPointF(5, 12), QPointF(19, 12))
    elif kind == "reset":
        stroke(2.2)
        p.drawArc(QRectF(5, 5, 14, 14), 40 * 16, 280 * 16)
        poly((16.5, 2.5), (20.5, 7.5), (14, 8.5))
    elif kind == "gear":
        p.translate(12, 12)
        for i in range(8):
            p.save()
            p.rotate(i * 45)
            p.drawRoundedRect(QRectF(-1.9, -10.6, 3.8, 5.2), 1.0, 1.0)
            p.restore()
        p.drawEllipse(QPointF(0, 0), 7.6, 7.6)
        p.setCompositionMode(QPainter.CompositionMode_Clear)
        p.drawEllipse(QPointF(0, 0), 3.3, 3.3)
    p.end()
    return pm


def icon(kind: str, size: int = 20, color="#ffffff") -> QIcon:
    return QIcon(glyph(kind, size, color))


# ───────────────────────────── стиль ─────────────────────────────

OVERLAY_QSS = """
#opanel { background: rgba(15,17,29,0.94); border: 1px solid rgba(255,255,255,0.16); border-radius: 26px; }
#ocard  { background: rgba(255,255,255,0.055); border: 1px solid rgba(255,255,255,0.10); border-radius: 20px; }
#ohead  { color: rgba(255,255,255,0.96); font-size: 16px; font-weight: 700; }
#osub   { color: rgba(255,255,255,0.50); font-size: 11px; }
#otext  { color: rgba(255,255,255,0.90); font-size: 13px; }
#obig   { color: white; font-size: 34px; font-weight: 700; }
#otrack { color: white; font-size: 14px; font-weight: 700; }
#oartist{ color: rgba(255,255,255,0.62); font-size: 12px; }
#owarn  { color: rgba(255,200,110,0.95); font-size: 11px; }
#otab { background: transparent; border: 1px solid transparent; border-radius: 14px; padding: 6px 9px;
        color: rgba(255,255,255,0.58); font-size: 12px; font-weight: 600; }
#otab:hover { background: rgba(139,124,255,0.16); color: white; }
#otab:checked { background: rgba(139,124,255,0.32); border: 1px solid rgba(176,164,255,0.55); border-radius: 14px; color: white; }
#obtn { background: rgba(139,124,255,0.30); border: 1px solid rgba(176,164,255,0.55); border-radius: 15px;
        padding: 8px 16px; color: white; font-size: 12.5px; font-weight: 600; }
#obtn:hover { background: rgba(139,124,255,0.50); border: 1px solid rgba(196,186,255,0.85); border-radius: 15px; }
#oghost { background: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.15); border-radius: 15px;
          padding: 7px 13px; color: rgba(255,255,255,0.88); font-size: 12px; }
#oghost:hover { background: rgba(139,124,255,0.22); border: 1px solid rgba(176,164,255,0.55); border-radius: 15px; }
#oghost:checked { background: rgba(139,124,255,0.34); border: 1px solid rgba(176,164,255,0.65); border-radius: 15px; }
#oicon { background: transparent; border: 1px solid transparent; border-radius: 16px; }
#oicon:hover { background: rgba(139,124,255,0.28); border: 1px solid rgba(176,164,255,0.55); border-radius: 16px; }
#oplay { background: rgba(255,255,255,0.95); border: none; border-radius: 24px; }
#oplay:hover { background: rgba(214,208,255,1.0); border: none; border-radius: 24px; }
QLineEdit, QSpinBox, QTimeEdit { background: rgba(0,0,0,0.30); border: 1px solid rgba(255,255,255,0.14);
        border-radius: 13px; padding: 7px 11px; color: white; font-size: 13px; selection-background-color: rgba(139,124,255,0.6); }
QLineEdit:focus, QSpinBox:focus, QTimeEdit:focus { border: 1px solid rgba(160,146,255,0.70); border-radius: 13px; }
QPlainTextEdit { background: rgba(0,0,0,0.30); border: 1px solid rgba(255,255,255,0.12); border-radius: 16px;
        padding: 10px; color: white; font-size: 13px; selection-background-color: rgba(139,124,255,0.6); }
QProgressBar { background: rgba(255,255,255,0.10); border: none; border-radius: 4px; max-height: 8px; min-height: 8px; }
QProgressBar::chunk { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #5a2bff, stop:1 #ff2fa0); border-radius: 4px; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 8px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,0.22); border-radius: 4px; min-height: 30px; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""

MENU_QSS = """
QMenu { background: rgba(19,21,35,0.98); border: 1px solid rgba(255,255,255,0.16); border-radius: 14px; padding: 6px; }
QMenu::item { padding: 7px 18px 7px 12px; border-radius: 9px; color: rgba(255,255,255,0.90); font-size: 12.5px; }
QMenu::item:selected { background: rgba(139,124,255,0.30); }
QMenu::item:disabled { color: rgba(255,255,255,0.42); font-size: 11px; }
QMenu::separator { height: 1px; background: rgba(255,255,255,0.10); margin: 5px 8px; }
"""


def dark_menu(parent: QWidget | None) -> QMenu:
    m = QMenu(parent)
    m.setWindowFlags(m.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    m.setAttribute(Qt.WA_TranslucentBackground)
    m.setStyleSheet(MENU_QSS)
    return m


def ibutton(kind: str, size=34, isize=18, name="oicon", tip="") -> QPushButton:
    b = QPushButton()
    b.setObjectName(name)
    b.setFixedSize(size, size)
    b.setIcon(icon(kind, isize))
    b.setIconSize(QSize(isize, isize))
    b.setCursor(Qt.PointingHandCursor)
    if tip:
        b.setToolTip(tip)
    return b


# ───────────────────────────── уведомления ─────────────────────────────

class Toast(QWidget):
    """Всплывашка поверх игры. Не забирает фокус, поэтому игра не сворачивается."""
    _alive: list["Toast"] = []

    def __init__(self, title: str, text: str, sub: str = "", pix: QPixmap | None = None, ms: int = 6500):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool |
                         Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(400, 88)
        self._ms = ms
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.setSpacing(14)
        ic = QLabel()
        ic.setFixedSize(46, 46)
        ic.setAlignment(Qt.AlignCenter)
        if pix is not None:
            ic.setPixmap(pix.scaled(44, 44, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        lay.addWidget(ic)
        col = QVBoxLayout()
        col.setSpacing(1)
        t = QLabel(title)
        t.setStyleSheet("color:white;font-size:14px;font-weight:700;background:transparent")
        x = QLabel(text)
        x.setWordWrap(True)
        x.setStyleSheet("color:rgba(255,255,255,0.86);font-size:12.5px;background:transparent")
        col.addWidget(t)
        col.addWidget(x)
        if sub:
            s = QLabel(sub)
            s.setStyleSheet("color:rgba(255,255,255,0.48);font-size:11px;background:transparent")
            col.addWidget(s)
        lay.addLayout(col, 1)

    @classmethod
    def show_toast(cls, title: str, text: str, sub: str = "", pix: QPixmap | None = None, ms: int = 6500):
        t = cls(title, text, sub, pix, ms)
        cls._alive.append(t)
        t.destroyed.connect(lambda *_: cls._alive.remove(t) if t in cls._alive else None)
        scr = QGuiApplication.primaryScreen()
        g = scr.geometry()
        idx = len(cls._alive) - 1
        t.move(g.center().x() - t.width() // 2, g.top() + 28 + idx * (t.height() + 10))
        t.setWindowOpacity(0.0)
        t.show()
        a = QPropertyAnimation(t, b"windowOpacity", t)
        a.setDuration(240)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.start()
        t._anim = a
        QTimer.singleShot(ms, t.fade_out)
        return t

    def fade_out(self):
        try:
            a = QPropertyAnimation(self, b"windowOpacity", self)
            a.setDuration(320)
            a.setStartValue(self.windowOpacity())
            a.setEndValue(0.0)
            a.finished.connect(self.close)
            a.start()
            self._anim = a
        except RuntimeError:
            pass

    def mousePressEvent(self, e):
        self.fade_out()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setBrush(QColor(17, 19, 32, 238))
        p.setPen(QPen(QColor(255, 255, 255, 46), 1.2))
        p.drawRoundedRect(r, 22, 22)
        grad = QLinearGradient(0, 0, 0, self.height())
        grad.setColorAt(0, QColor("#5a2bff"))
        grad.setColorAt(1, QColor("#ff2fa0"))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(grad))
        p.drawRoundedRect(QRectF(7, 18, 3.5, self.height() - 36), 1.7, 1.7)
        p.end()


# ───────────────────────────── глобальная горячая клавиша ─────────────────────────────

def parse_hotkey(combo: str) -> tuple[int, int] | None:
    mods, vk = 0, 0
    for part in [x.strip() for x in combo.split("+") if x.strip()]:
        low = part.lower()
        if low in ("alt",):
            mods |= 1
        elif low in ("ctrl", "control"):
            mods |= 2
        elif low == "shift":
            mods |= 4
        elif low in ("win", "meta"):
            mods |= 8
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif low.startswith("f") and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
            vk = 0x70 + int(low[1:]) - 1
        else:
            return None
    return (mods, vk) if vk else None


class HotkeyListener(QObject):
    """Глобальная горячая клавиша. Два независимых механизма (на случай, если один не сработает):
    1) RegisterHotKey — «настоящая» горячая клавиша, не пускает нажатие в игру;
    2) опрос GetAsyncKeyState — работает, даже если комбинацию уже заняла другая программа.
    Повторное срабатывание в течение 0.45 с отбрасывается."""
    triggered = Signal(object)          # (hwnd, заголовок, x, y, w, h) окна, активного в момент нажатия

    def __init__(self):
        super().__init__()
        self._tid = 0
        self._thread: threading.Thread | None = None
        self._poll: threading.Thread | None = None
        self._poll_stop = threading.Event()
        self._last = 0.0
        self.ok = False                 # RegisterHotKey удался (иначе работает только опрос)

    def set_combo(self, combo: str) -> bool:
        self.stop()
        parsed = parse_hotkey(combo)
        if not IS_WIN or not parsed:
            self.ok = False
            return False
        mods, vk = parsed
        ready = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(mods, vk, ready), daemon=True, name="aurora-hotkey")
        self._thread.start()
        ready.wait(1.0)
        self._poll_stop = threading.Event()
        self._poll = threading.Thread(target=self._poll_run, args=(mods, vk, self._poll_stop), daemon=True,
                                      name="aurora-hotkey-poll")
        self._poll.start()
        olog(f"hotkey {combo}: RegisterHotKey={'OK' if self.ok else 'занята (работает опрос клавиш)'}")
        return True

    def _fire(self):
        now = time.monotonic()
        if now - self._last < 0.45:
            return
        self._last = now
        try:
            u = ctypes.windll.user32
            hwnd = int(u.GetForegroundWindow() or 0)
            try:
                title, rect = win_info(hwnd)        # здесь, а не в GUI-потоке: чужое окно может не отвечать
            except Exception:                       # noqa: BLE001
                title, rect = "", None
            olog(f"hotkey: hwnd={hwnd} title={title!r}")
            self.triggered.emit((hwnd, title, *((rect.x(), rect.y(), rect.width(), rect.height()) if rect else (0, 0, 0, 0))))
        except Exception:                           # noqa: BLE001
            olog("hotkey _fire:\n" + traceback.format_exc(limit=3))

    def _run(self, mods: int, vk: int, ready: threading.Event):
        from ctypes import wintypes
        u, k = ctypes.windll.user32, ctypes.windll.kernel32
        self._tid = k.GetCurrentThreadId()
        self.ok = bool(u.RegisterHotKey(None, 0xA11A, mods | 0x4000, vk))     # MOD_NOREPEAT
        ready.set()
        if not self.ok:
            return
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:                                         # WM_HOTKEY
                self._fire()
        u.UnregisterHotKey(None, 0xA11A)

    def _poll_run(self, mods: int, vk: int, stop: threading.Event):
        u = ctypes.windll.user32
        need = [k for bit, k in ((1, 0x12), (2, 0x11), (4, 0x10), (8, 0x5B)) if mods & bit] + [vk]
        held = False
        while not stop.is_set():
            try:
                down = all(u.GetAsyncKeyState(k) & 0x8000 for k in need)
            except Exception:                       # noqa: BLE001
                down = False
            if down and not held:
                held = True
                self._fire()
            elif not down:
                held = False
            stop.wait(0.016)

    def stop(self):
        self._poll_stop.set()
        if IS_WIN and self._tid and self._thread and self._thread.is_alive():
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)    # WM_QUIT
            self._thread.join(0.6)
        self._tid, self._thread, self.ok = 0, None, False


# ───────────────────────────── системная информация ─────────────────────────────

class StatsSampler:
    def __init__(self):
        self._last = None

    def sample(self) -> tuple[float, float]:
        return self._cpu(), self._ram()

    def _cpu(self) -> float:
        try:
            if IS_WIN:
                from ctypes import wintypes
                idle, kern, user = (wintypes.FILETIME() for _ in range(3))
                ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
                f = lambda t: (t.dwHighDateTime << 32) | t.dwLowDateTime       # noqa: E731
                cur = (f(idle), f(kern) + f(user))
            else:
                parts = [int(x) for x in open("/proc/stat").readline().split()[1:8]]
                cur = (parts[3] + parts[4], sum(parts))
            prev, self._last = self._last, cur
            if not prev:
                return 0.0
            di, dt = cur[0] - prev[0], cur[1] - prev[1]
            return max(0.0, min(100.0, 100.0 * (1 - di / dt))) if dt > 0 else 0.0
        except Exception:                                                      # noqa: BLE001
            return 0.0

    @staticmethod
    def _ram() -> float:
        try:
            if IS_WIN:
                class MS(ctypes.Structure):
                    _fields_ = [("l", ctypes.c_ulong), ("load", ctypes.c_ulong), ("a", ctypes.c_ulonglong),
                                ("b", ctypes.c_ulonglong), ("c", ctypes.c_ulonglong), ("d", ctypes.c_ulonglong),
                                ("e", ctypes.c_ulonglong), ("f", ctypes.c_ulonglong), ("g", ctypes.c_ulonglong)]
                ms = MS()
                ms.l = ctypes.sizeof(MS)
                ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
                return float(ms.load)
            mem = {l.split(":")[0]: int(l.split()[1]) for l in open("/proc/meminfo")}
            return 100.0 * (1 - mem["MemAvailable"] / mem["MemTotal"])
        except Exception:                                                      # noqa: BLE001
            return 0.0


# ───────────────────────────── Windows: окно игры ─────────────────────────────
# ВАЖНО: все вызовы к чужим окнам (игра) делаются либо в потоке горячей клавиши, либо без блокировки:
# раньше AttachThreadInput / GetWindowText на «занятом» полноэкранном окне вешали GUI-поток лаунчера.

_UD = None
_KD = None


def _user32():
    global _UD
    if _UD is None:
        from ctypes import wintypes as W
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.GetForegroundWindow.restype = W.HWND
        u.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
        u.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
        u.SetForegroundWindow.argtypes = [W.HWND]
        u.SetWindowPos.argtypes = [W.HWND, W.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, W.UINT]
        u.IsWindowVisible.argtypes = [W.HWND]
        u.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.UINT, W.UINT,
                                          ctypes.POINTER(ctypes.c_size_t)]
        u.SendMessageTimeoutW.restype = W.LPARAM
        u.ClipCursor.argtypes = [ctypes.c_void_p]
        u.ShowCursor.argtypes = [W.BOOL]
        _UD = u
    return _UD


def _kernel32():
    global _KD
    if _KD is None:
        from ctypes import wintypes as W
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
        k.OpenProcess.restype = W.HANDLE
        k.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
        k.CloseHandle.argtypes = [W.HANDLE]
        _KD = k
    return _KD


def safe_title(hwnd: int) -> str:
    """Заголовок чужого окна с таймаутом 150 мс: не повисает, даже если окно игры «зависло»."""
    try:
        u = _user32()
        buf = ctypes.create_unicode_buffer(256)
        res = ctypes.c_size_t(0)
        ok = u.SendMessageTimeoutW(hwnd, 0x000D, 255, ctypes.addressof(buf), 0x0003, 150, ctypes.byref(res))
        return buf.value if ok else ""
    except Exception:                                                          # noqa: BLE001
        return ""


def proc_path(hwnd: int) -> str:
    try:
        from ctypes import wintypes as W
        u, k = _user32(), _kernel32()
        pid = W.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        h = k.OpenProcess(0x1000, False, pid.value)
        if not h:
            return ""
        size = W.DWORD(520)
        pb = ctypes.create_unicode_buffer(520)
        path = pb.value if k.QueryFullProcessImageNameW(h, 0, pb, ctypes.byref(size)) else ""
        k.CloseHandle(h)
        return path
    except Exception:                                                          # noqa: BLE001
        return ""


def win_info(hwnd: int) -> tuple[str, QRect | None]:
    """(заголовок, прямоугольник) окна hwnd; пусто, если не Windows или окно наше."""
    if not IS_WIN or not hwnd:
        return "", None
    try:
        from ctypes import wintypes as W
        u = _user32()
        pid = W.DWORD()
        u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == os.getpid():
            return "", None
        r = W.RECT()
        u.GetWindowRect(hwnd, ctypes.byref(r))
        title = safe_title(hwnd) or Path(proc_path(hwnd)).stem
        return title, QRect(r.left, r.top, r.right - r.left, r.bottom - r.top)
    except Exception:                                                          # noqa: BLE001
        return "", None


def force_foreground(hwnd: int):
    """Переключить фокус в отдельном потоке: SetForegroundWindow может ждать «занятое» окно игры."""
    if not IS_WIN or not hwnd:
        return

    def work():
        try:
            _user32().SetForegroundWindow(hwnd)
        except Exception:                                                      # noqa: BLE001
            pass
    threading.Thread(target=work, daemon=True).start()


def set_topmost(hwnd: int):
    """Поднять окно над всеми, в т.ч. над окном игры, которое тоже «topmost»."""
    if not IS_WIN or not hwnd:
        return
    try:
        from ctypes import wintypes as W
        _user32().SetWindowPos(hwnd, W.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
    except Exception:                                                          # noqa: BLE001
        pass


def free_cursor():
    """Игры зажимают курсор в своё окно (ClipCursor) и прячут его — освобождаем."""
    if not IS_WIN:
        return
    try:
        u = _user32()
        u.ClipCursor(None)
        for _ in range(8):
            if u.ShowCursor(True) >= 0:
                break
    except Exception:                                                          # noqa: BLE001
        pass


MEDIA_KEYS = {"toggle": 0xB3, "next": 0xB0, "prev": 0xB1, "mute": 0xAD, "vol_up": 0xAF, "vol_down": 0xAE}


def send_media_key(name: str):
    """Запасной путь: медиа-клавиша Windows (работает со всеми плеерами и браузерами)."""
    if not IS_WIN or name not in MEDIA_KEYS:
        return
    try:
        u = ctypes.windll.user32
        u.keybd_event(MEDIA_KEYS[name], 0, 0, 0)
        u.keybd_event(MEDIA_KEYS[name], 0, 2, 0)
    except Exception:                                                          # noqa: BLE001
        pass


# ───────────────────────────── медиа (Windows SMTC) ─────────────────────────────

APP_NAMES = (("yandex", "Яндекс Музыка"), ("spotify", "Spotify"), ("chrome", "Chrome"), ("msedge", "Edge"),
             ("edge", "Edge"), ("firefox", "Firefox"), ("opera", "Opera"), ("brave", "Brave"),
             ("vivaldi", "Vivaldi"), ("browser", "Яндекс Браузер"), ("vlc", "VLC"), ("itunes", "iTunes"),
             ("applemusic", "Apple Music"), ("zunemusic", "Groove"), ("telegram", "Telegram"),
             ("discord", "Discord"))


def friendly_app(aid: str) -> str:
    low = (aid or "").lower()
    for key, name in APP_NAMES:
        if key in low:
            return name
    return (aid or "Плеер").split("!")[0].split(".")[-1] or "Плеер"


BROWSER_EXES = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "opera.exe": "Opera",
                "opera_gx.exe": "Opera GX", "brave.exe": "Brave", "vivaldi.exe": "Vivaldi", "browser.exe": "Яндекс Браузер",
                "yandex.exe": "Яндекс Браузер"}
BROWSER_SUFFIX = (" - Google Chrome", " – Google Chrome", " - Microsoft Edge", " – Microsoft\u200b Edge",
                  " — Mozilla Firefox", " - Mozilla Firefox", " - Opera", " - Brave", " - Vivaldi", " - Яндекс Браузер",
                  " — Яндекс Браузер", " - Yandex")
WEB_PLAYERS = (("youtube music", "YouTube Music"), (" - youtube", "YouTube"), ("яндекс музыка", "Яндекс Музыка"),
               ("yandex music", "Яндекс Музыка"), ("music.yandex", "Яндекс Музыка"), ("soundcloud", "SoundCloud"),
               ("vk музыка", "VK Музыка"), ("vk music", "VK Музыка"), ("spotify", "Spotify (web)"),
               ("twitch", "Twitch"), ("deezer", "Deezer"))


def title_sessions() -> list[dict]:
    """Запасной способ БЕЗ winsdk: читаем заголовки окон Spotify, Яндекс Музыки и браузеров (активная вкладка)."""
    if not IS_WIN:
        return []
    out: list[dict] = []
    try:
        from ctypes import wintypes as W
        u = _user32()
        found: list[int] = []
        cb_t = ctypes.WINFUNCTYPE(ctypes.c_bool, W.HWND, W.LPARAM)

        def cb(hwnd, _lp):
            if u.IsWindowVisible(hwnd):
                found.append(int(hwnd))
            return True
        u.EnumWindows.argtypes = [cb_t, W.LPARAM]
        u.EnumWindows(cb_t(cb), 0)
        seen = set()
        for hwnd in found:
            exe = Path(proc_path(hwnd)).name.lower()
            if not exe:
                continue
            is_browser = exe in BROWSER_EXES
            is_spotify = exe == "spotify.exe"
            is_ymusic = "yandex" in exe and "music" in exe or "яндекс" in exe and "музык" in exe
            if not (is_browser or is_spotify or is_ymusic):
                continue
            title = safe_title(hwnd).strip()
            if not title:
                continue
            if is_spotify:
                idle = title.lower() in ("spotify", "spotify free", "spotify premium")
                artist, _, song = title.partition(" - ")
                d = {"app": "Spotify", "title": song or title, "artist": artist if song else "", "playing": not idle}
            elif is_ymusic:
                d = {"app": "Яндекс Музыка", "title": title, "artist": "", "playing": True}
            else:
                t = title
                for suf in BROWSER_SUFFIX:
                    if t.endswith(suf):
                        t = t[: -len(suf)]
                        break
                low = t.lower()
                app = next((n for k, n in WEB_PLAYERS if k in low), None)
                if not app:
                    continue
                for k in (" - YouTube", " - YouTube Music", " — Яндекс Музыка", " - Яндекс Музыка"):
                    if t.endswith(k):
                        t = t[: -len(k)]
                d = {"app": f"{app} · {BROWSER_EXES[exe]}", "title": t, "artist": "", "playing": True}
            key = f"title:{exe}:{d['app']}"
            if key in seen:
                continue
            seen.add(key)
            d.update(id=key, pos=0.0, dur=0.0, thumb=None, current=False, titles_only=True)
            out.append(d)
    except Exception as ex:                                                    # noqa: BLE001
        olog(f"title_sessions: {type(ex).__name__}: {ex}")
    return out


PS_SMTC = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) { $t = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime]
[void][Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties,Windows.Media.Control,ContentType=WindowsRuntime]
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
[Console]::Out.WriteLine('READY')
while ($true) {
  $items = @()
  foreach ($s in $mgr.GetSessions()) {
    try {
      $p = Await ($s.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
      $tl = $s.GetTimelineProperties()
      $items += (@{ id = $s.SourceAppUserModelId; title = [string]$p.Title; artist = [string]$p.Artist;
                    status = [string]$s.GetPlaybackInfo().PlaybackStatus; pos = [double]$tl.Position.TotalSeconds;
                    dur = [double]($tl.EndTime - $tl.StartTime).TotalSeconds } | ConvertTo-Json -Compress)
    } catch { }
  }
  [Console]::Out.WriteLine('[' + ($items -join ',') + ']')
  Start-Sleep -Milliseconds 1000
}
"""


def sessions_from_ps(line: str) -> list[dict]:
    out = []
    for it in json.loads(line):
        out.append({"id": it.get("id", ""), "app": friendly_app(it.get("id", "")), "title": it.get("title", ""),
                    "artist": it.get("artist", ""), "playing": it.get("status") == "Playing",
                    "pos": float(it.get("pos") or 0), "dur": max(0.0, float(it.get("dur") or 0)),
                    "thumb": None, "current": not out})
    return out


class MediaBackend(QObject):
    """Что играет в системе. 1) Windows Media Transport Controls через winsdk/winrt (название, обложка, прогресс,
    любые браузеры, Яндекс Музыка, Spotify); 2) если их нет или они сломались — заголовки окон."""
    updated = Signal(list)

    def __init__(self):
        super().__init__()
        self.available = False          # SMTC работает
        self.mode = "none"              # smtc | titles | none
        self.reason = ""
        self._loop: asyncio.AbstractEventLoop | None = None
        self._mgr = None
        self._root = "winsdk"
        self._stop = False
        self._thumbs: dict[tuple, bytes | None] = {}
        self._err_logged: set[str] = set()

    def start(self):
        if not IS_WIN:
            self.reason = "только Windows"
            return
        threading.Thread(target=self._main, daemon=True, name="aurora-media").start()

    def stop(self):
        self._stop = True
        try:
            if getattr(self, "_proc", None):
                self._proc.kill()
        except Exception:                                                      # noqa: BLE001
            pass

    def _once(self, key: str, msg: str):
        if key not in self._err_logged:
            self._err_logged.add(key)
            olog(msg)

    def _main(self):
        M = None
        for root in ("winsdk", "winrt"):
            try:
                mod = __import__(f"{root}.windows.media.control", fromlist=["x"])
                M = mod.GlobalSystemMediaTransportControlsSessionManager
                self._root = root
                break
            except Exception as ex:                                            # noqa: BLE001
                self._once(f"imp-{root}", f"{root}: не импортируется ({type(ex).__name__}: {ex})")
        if M is None:
            self.reason = "нет winsdk"
            if not self._ps_loop():                       # PowerShell: тоже Windows Media Controls, но без pip
                self._titles_loop()
            return
        try:
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self._loop.run_until_complete(self._poll(M))
        except Exception as ex:                                                # noqa: BLE001
            self.available = False
            self.reason = f"{self._root}: {type(ex).__name__}"
            olog("SMTC упал, перехожу на заголовки окон:\n" + traceback.format_exc(limit=4))
            self._titles_loop()

    def _ps_loop(self) -> bool:
        """SMTC через встроенный в Windows PowerShell: видит ВСЕ вкладки/плееры, не только активное окно."""
        import queue
        import subprocess
        try:
            enc = base64.b64encode(PS_SMTC.encode("utf-16-le")).decode("ascii")
            self._proc = subprocess.Popen(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-EncodedCommand", enc],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=0x08000000)
        except OSError as ex:
            olog(f"PowerShell не запустился: {ex}")
            return False
        q: "queue.Queue[str | None]" = queue.Queue()

        def reader():
            for raw in self._proc.stdout:
                q.put(raw.decode("utf-8", "replace").strip())
            q.put(None)
        threading.Thread(target=reader, daemon=True, name="aurora-ps-reader").start()
        try:
            first = q.get(timeout=12)
        except queue.Empty:
            first = None
        if first != "READY":
            olog(f"PowerShell SMTC не заработал (получено: {first!r})")
            try:
                self._proc.kill()
            except Exception:                                                  # noqa: BLE001
                pass
            return False
        self.available, self.mode = True, "smtc-ps"
        olog("SMTC подключен через PowerShell")
        while not self._stop:
            try:
                line = q.get(timeout=3)
            except queue.Empty:
                continue
            if line is None:
                olog("PowerShell SMTC завершился")
                return self._stop or bool(self._titles_loop())
            if not line.startswith("["):
                continue
            try:
                sessions = sessions_from_ps(line)
            except Exception as ex:                                            # noqa: BLE001
                self._once("ps-json", f"PowerShell JSON: {ex}")
                continue
            self.updated.emit(sessions or title_sessions())
        return True

    def _titles_loop(self):
        self.mode = "titles"
        while not self._stop:
            self.updated.emit(title_sessions())
            time.sleep(1.5)

    async def _poll(self, M):
        self._mgr = await M.request_async()
        self.available = True
        self.mode = "smtc"
        olog(f"SMTC подключен ({self._root})")
        while not self._stop:
            out = []
            try:
                cur = self._mgr.get_current_session()
                cur_id = cur.source_app_user_model_id if cur else None
                for s in self._mgr.get_sessions():
                    d = await self._describe(s)
                    d["current"] = d["id"] == cur_id
                    out.append(d)
            except Exception as ex:                                            # noqa: BLE001
                self._once("poll", f"SMTC poll: {type(ex).__name__}: {ex}")
            if not out:                                                        # SMTC пуст — пробуем заголовки окон
                out = await asyncio.get_running_loop().run_in_executor(None, title_sessions)
            self.updated.emit(out)
            await asyncio.sleep(1.0)

    async def _describe(self, s) -> dict:
        aid = s.source_app_user_model_id
        d = {"id": aid, "app": friendly_app(aid), "title": "", "artist": "", "playing": False,
             "pos": 0.0, "dur": 0.0, "thumb": None}
        try:
            props = await s.try_get_media_properties_async()
            d["title"], d["artist"] = props.title or "", props.artist or ""
        except Exception as ex:                                                # noqa: BLE001
            self._once("props", f"media_properties: {type(ex).__name__}: {ex}")
        try:
            d["playing"] = int(s.get_playback_info().playback_status) == 4
            tl = s.get_timeline_properties()
            d["pos"] = tl.position.total_seconds()
            d["dur"] = max(0.0, (tl.end_time - tl.start_time).total_seconds())
        except Exception as ex:                                                # noqa: BLE001
            self._once("timeline", f"timeline: {type(ex).__name__}: {ex}")
        try:
            key = (aid, d["title"], d["artist"])
            if key not in self._thumbs:
                self._thumbs[key] = await self._thumb(props)
                if len(self._thumbs) > 24:
                    self._thumbs.pop(next(iter(self._thumbs)))
            d["thumb"] = self._thumbs[key]
        except Exception:                                                      # noqa: BLE001
            pass
        return d

    async def _thumb(self, props) -> bytes | None:
        try:
            ref = props.thumbnail
            if not ref:
                return None
            st = __import__(f"{self._root}.windows.storage.streams", fromlist=["x"])
            stream = await ref.open_read_async()
            buf = st.Buffer(5_000_000)
            await stream.read_async(buf, buf.capacity, st.InputStreamOptions.READ_AHEAD)
            arr = bytearray(buf.length)
            st.DataReader.from_buffer(buf).read_bytes(arr)
            return bytes(arr)
        except Exception as ex:                                                # noqa: BLE001
            self._once("thumb", f"thumbnail: {type(ex).__name__}: {ex}")
            return None

    def command(self, aid: str | None, what: str, value: float = 0.0):
        """toggle | next | prev | seek. Для заголовочных сессий и без SMTC — медиа-клавиши Windows."""
        if what in MEDIA_KEYS and (not self._loop or not self._mgr or not aid or str(aid).startswith("title:")):
            send_media_key(what)
            return
        if not self._loop or not self._mgr or not aid:
            return

        async def run():
            for s in self._mgr.get_sessions():
                if s.source_app_user_model_id == aid:
                    if what == "toggle":
                        await s.try_toggle_play_pause_async()
                    elif what == "next":
                        await s.try_skip_next_async()
                    elif what == "prev":
                        await s.try_skip_previous_async()
                    elif what == "seek":
                        await s.try_change_playback_position_async(int(value * 10_000_000))
                    return
        fut = asyncio.run_coroutine_threadsafe(run(), self._loop)
        fut.add_done_callback(lambda f: f.exception() and olog(f"команда {what}: {f.exception()}"))


def rounded_pix(data: bytes | None, size: int, radius: int, fallback_letter: str = "♪") -> QPixmap:
    dpr = 2
    out = QPixmap(size * dpr, size * dpr)
    out.setDevicePixelRatio(dpr)
    out.fill(Qt.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
    p.setClipPath(path)
    src = QPixmap()
    if data and src.loadFromData(data) and not src.isNull():
        src = src.scaled(size * dpr, size * dpr, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawPixmap(QRectF(0, 0, size, size), src, QRectF((src.width() - size * dpr) / 2,
                                                            (src.height() - size * dpr) / 2, size * dpr, size * dpr))
    else:
        g = QLinearGradient(0, 0, size, size)
        g.setColorAt(0, QColor("#5a2bff"))
        g.setColorAt(1, QColor("#ff2fa0"))
        p.fillRect(QRectF(0, 0, size, size), g)
        f = QFont()
        f.setPixelSize(int(size * 0.46))
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(255, 255, 255, 230))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, fallback_letter)
    p.end()
    return out


def pick_session(sessions: list[dict], sel_id: str | None) -> dict | None:
    if not sessions:
        return None
    if sel_id:
        for s in sessions:
            if s["id"] == sel_id:
                return s
    for s in sessions:
        if s["playing"]:
            return s
    for s in sessions:
        if s.get("current"):
            return s
    return sessions[0]


# ───────────────────────────── плеер ─────────────────────────────

class ProgressBar(QWidget):
    seekRequested = Signal(float)       # 0..1

    def __init__(self):
        super().__init__()
        self.setFixedHeight(16)
        self._v = 0.0
        self.setCursor(Qt.PointingHandCursor)

    def set_value(self, v: float):
        self._v = max(0.0, min(1.0, v))
        self.update()

    def mousePressEvent(self, e):
        if self.width() > 0:
            self.seekRequested.emit(max(0.0, min(1.0, e.position().x() / self.width())))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y, h = self.height() / 2 - 2.5, 5
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 255, 255, 38))
        p.drawRoundedRect(QRectF(0, y, self.width(), h), 2.5, 2.5)
        w = self.width() * self._v
        g = QLinearGradient(0, 0, max(1, self.width()), 0)
        g.setColorAt(0, QColor("#5a2bff"))
        g.setColorAt(1, QColor("#ff2fa0"))
        p.setBrush(QBrush(g))
        p.drawRoundedRect(QRectF(0, y, w, h), 2.5, 2.5)
        p.setBrush(QColor("white"))
        p.drawEllipse(QPointF(max(5.0, min(self.width() - 5.0, w)), y + h / 2), 5, 5)
        p.end()


class PlayerCard(QFrame):
    """Карточка в духе Apple Music: обложка, трек, прогресс, управление, ▾ выбор источника, 📌 закрепить."""
    pinToggled = Signal(bool)

    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.ctl = ctl
        self.setObjectName("ocard")
        self._sessions: list[dict] = []
        self._cur: dict | None = None
        self._stamp = time.monotonic()
        self._cover_key = None

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 12)
        root.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(14)
        self.cover = QLabel()
        self.cover.setFixedSize(84, 84)
        self.cover.setPixmap(rounded_pix(None, 84, 16))
        top.addWidget(self.cover)
        info = QVBoxLayout()
        info.setSpacing(2)
        self.app = QLabel("Плеер")
        self.app.setObjectName("osub")
        self.title = QLabel("Ничего не играет")
        self.title.setObjectName("otrack")
        self.artist = QLabel("Включи YouTube, Яндекс Музыку или Spotify")
        self.artist.setObjectName("oartist")
        self.artist.setWordWrap(True)
        info.addWidget(self.app)
        info.addWidget(self.title)
        info.addWidget(self.artist)
        info.addStretch(1)
        top.addLayout(info, 1)
        side = QVBoxLayout()
        self.btn_src = ibutton("chevron", 32, 18, tip="Выбрать источник (браузер, Яндекс Музыка, Spotify…)")
        self.btn_src.clicked.connect(self.choose_source)
        self.btn_pin = ibutton("pin", 32, 16, tip="Закрепить мини-плеер на окне игры")
        self.btn_pin.setCheckable(True)
        self.btn_pin.toggled.connect(self._pin)
        side.addWidget(self.btn_src)
        side.addWidget(self.btn_pin)
        side.addStretch(1)
        top.addLayout(side)
        root.addLayout(top)

        self.bar = ProgressBar()
        self.bar.seekRequested.connect(self._seek)
        root.addWidget(self.bar)
        tl = QHBoxLayout()
        self.t_pos, self.t_dur = QLabel("0:00"), QLabel("0:00")
        for l in (self.t_pos, self.t_dur):
            l.setObjectName("osub")
            l.setMinimumWidth(56)
        tl.addWidget(self.t_pos)
        tl.addStretch(1)
        tl.addWidget(self.t_dur)
        root.addLayout(tl)

        ctl_row = QHBoxLayout()
        ctl_row.setSpacing(6)
        ctl_row.addWidget(ibutton("vol_down", 34, 18, tip="Тише"))
        ctl_row.addStretch(1)
        self.b_prev = ibutton("prev", 42, 22, tip="Предыдущий")
        self.b_play = QPushButton()
        self.b_play.setObjectName("oplay")
        self.b_play.setFixedSize(48, 48)
        self.b_play.setCursor(Qt.PointingHandCursor)
        self.b_play.setIconSize(QSize(24, 24))
        self.b_next = ibutton("next", 42, 22, tip="Следующий")
        ctl_row.addWidget(self.b_prev)
        ctl_row.addWidget(self.b_play)
        ctl_row.addWidget(self.b_next)
        ctl_row.addStretch(1)
        ctl_row.addWidget(ibutton("vol_up", 34, 18, tip="Громче"))
        root.addLayout(ctl_row)
        vd, vu = ctl_row.itemAt(0).widget(), ctl_row.itemAt(ctl_row.count() - 1).widget()
        vd.clicked.connect(lambda: send_media_key("vol_down"))
        vu.clicked.connect(lambda: send_media_key("vol_up"))
        self.b_prev.clicked.connect(lambda: ctl.media.command(self._aid(), "prev"))
        self.b_next.clicked.connect(lambda: ctl.media.command(self._aid(), "next"))
        self.b_play.clicked.connect(lambda: ctl.media.command(self._aid(), "toggle"))

        self.hint = QLabel("")
        self.hint.setObjectName("owarn")
        self.hint.setWordWrap(True)
        root.addWidget(self.hint)
        self._set_play_icon(False)

        self._tick = QTimer(self)
        self._tick.setInterval(500)
        self._tick.timeout.connect(self._refresh_time)
        self._tick.start()
        ctl.media.updated.connect(self.set_state)
        self._update_hint()

    def _aid(self):
        return self._cur["id"] if self._cur else None

    def _set_play_icon(self, playing: bool):
        self.b_play.setIcon(icon("pause" if playing else "play", 24, "#14162a"))

    def _pin(self, on: bool):
        self.pinToggled.emit(on)

    def _seek(self, frac: float):
        if self._cur and self._cur["dur"] > 0 and not self._cur.get("titles_only"):
            self.ctl.media.command(self._aid(), "seek", frac * self._cur["dur"])

    def _update_hint(self):
        m = self.ctl.media
        if not IS_WIN:
            self.hint.setText("Плеер работает только в Windows.")
        elif m.mode == "smtc-ps":
            self.hint.setText("Без обложки и перемотки (pip install winsdk добавит их). Название и кнопки работают.")
        elif m.mode == "titles":
            why = " (pip install winsdk — тогда будут обложка и прогресс)" if m.reason == "нет winsdk" else f" ({m.reason})"
            self.hint.setText("Определяю трек по заголовкам окон" + why + ". Кнопки работают.")
        else:
            self.hint.setText("")

    def set_state(self, sessions: list[dict]):
        self._sessions = sessions
        self._cur = pick_session(sessions, self.ctl.sel_id)
        c = self._cur
        self._stamp = time.monotonic()
        if not c:
            self.app.setText("Плеер")
            self.title.setText("Ничего не играет")
            self.artist.setText("Включи YouTube, Яндекс Музыку или Spotify")
            self._set_play_icon(False)
            if self._cover_key != "none":
                self.cover.setPixmap(rounded_pix(None, 84, 16))
                self._cover_key = "none"
            self.bar.set_value(0)
            self.t_pos.setText("0:00")
            self.t_dur.setText("0:00")
        else:
            self.app.setText(c["app"] + ("  ·  выбран вручную" if self.ctl.sel_id else ""))
            self.title.setText(c["title"] or "Без названия")
            self.artist.setText(c["artist"] or c["app"])
            self._set_play_icon(c["playing"])
            key = (c["id"], c["title"], c["artist"], len(c["thumb"] or b""))
            if key != self._cover_key:
                self.cover.setPixmap(rounded_pix(c["thumb"], 84, 16, (c["title"] or "♪")[:1].upper()))
                self._cover_key = key
            self._refresh_time()
        self._update_hint()

    def _refresh_time(self):
        c = self._cur
        if not c:
            return
        pos = c["pos"] + ((time.monotonic() - self._stamp) if c["playing"] else 0)
        if c["dur"] > 0:
            pos = min(pos, c["dur"])
        self.bar.set_value(pos / c["dur"] if c["dur"] > 0 else 0)
        self.t_pos.setText(fmt_time(pos))
        self.t_dur.setText(fmt_time(c["dur"]) if c["dur"] > 0 else "live")

    def choose_source(self):
        m = dark_menu(self)
        h = m.addAction("Что управлять")
        h.setEnabled(False)
        a = m.addAction(("✓  " if not self.ctl.sel_id else "     ") + "Автоматически (то, что играет)")
        a.triggered.connect(lambda: self._pick(None))
        for s in self._sessions:
            label = f"{s['app']}  —  {s['title'] or 'пауза'}"
            if len(label) > 52:
                label = label[:51] + "…"
            a = m.addAction(("✓  " if self.ctl.sel_id == s["id"] else "     ") + label)
            a.triggered.connect(lambda _=False, i=s["id"]: self._pick(i))
        if not self._sessions:
            e = m.addAction("Пока нет активных плееров")
            e.setEnabled(False)
        m.exec(self.btn_src.mapToGlobal(QPoint(-260, self.btn_src.height() + 4)))

    def _pick(self, sid):
        self.ctl.sel_id = sid
        self.ctl.store.data.setdefault("settings", {})["player_source"] = sid
        self.ctl.store.save()
        self.set_state(self._sessions)


# ───────────────────────────── закрепление: виджеты, которые живут поверх экрана ─────────────────────────────

PIN_KINDS = {"player": "Плеер", "timer": "Таймер", "reminders": "Напоминания", "notes": "Заметки", "stats": "Система"}


class PinnedWindow(QWidget):
    """Закреплённый виджет: всегда сверху (в игре и на рабочем столе), перетаскивается за верхнюю полосу."""

    def __init__(self, ctl: "OverlayController", kind: str, body: QWidget, focus: bool = False):
        flags = Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        if not focus:
            flags |= Qt.WindowDoesNotAcceptFocus
        super().__init__(None, flags)
        self.ctl, self.kind = ctl, kind
        self.setAttribute(Qt.WA_TranslucentBackground)
        if not focus:
            self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setStyleSheet(OVERLAY_QSS)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 4, 8, 12)
        lay.setSpacing(4)
        head = QHBoxLayout()
        t = QLabel("⠿  " + PIN_KINDS.get(kind, kind))
        t.setObjectName("osub")
        head.addWidget(t, 1)
        x = ibutton("close", 22, 11, tip="Открепить")
        x.clicked.connect(lambda: ctl.toggle_pin(kind, False))
        head.addWidget(x)
        lay.addLayout(head)
        lay.addWidget(body)
        self.body = body
        self._drag = None
        self.setWindowOpacity(0.97)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < 30:
            self._drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.ctl.pin_moved(self.kind, self.pos())

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(17, 19, 32, 238))
        p.setPen(QPen(QColor(255, 255, 255, 46), 1.2))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 20, 20)
        p.end()


class PlayerPinBody(QWidget):
    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.ctl = ctl
        self._cur = None
        self._ckey = None
        self.setFixedWidth(318)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.cover = QLabel()
        self.cover.setFixedSize(56, 56)
        self.cover.setPixmap(rounded_pix(None, 56, 12))
        lay.addWidget(self.cover)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.title = QLabel("Ничего не играет")
        self.title.setObjectName("otrack")
        self.title.setStyleSheet("font-size:13px;")
        self.artist = QLabel("")
        self.artist.setObjectName("oartist")
        col.addStretch(1)
        col.addWidget(self.title)
        col.addWidget(self.artist)
        col.addStretch(1)
        lay.addLayout(col, 1)
        self.b_prev, self.b_play, self.b_next = ibutton("prev", 30, 15), ibutton("play", 34, 18), ibutton("next", 30, 15)
        for b in (self.b_prev, self.b_play, self.b_next):
            lay.addWidget(b)
        self.b_prev.clicked.connect(lambda: ctl.media.command(self._aid(), "prev"))
        self.b_next.clicked.connect(lambda: ctl.media.command(self._aid(), "next"))
        self.b_play.clicked.connect(lambda: ctl.media.command(self._aid(), "toggle"))
        ctl.media.updated.connect(self.set_state)
        self.set_state(ctl.sessions)

    def _aid(self):
        return self._cur["id"] if self._cur else None

    def set_state(self, sessions):
        c = self._cur = pick_session(sessions, self.ctl.sel_id)
        full = (c["title"] if c else "") or "Ничего не играет"
        self.title.setText(full if len(full) < 30 else full[:29] + "…")
        self.artist.setText(((c["artist"] or c["app"]) if c else "")[:40])
        self.b_play.setIcon(icon("pause" if c and c["playing"] else "play", 18))
        key = (c["id"], c["title"], len(c["thumb"] or b"")) if c else None
        if key != self._ckey:
            self.cover.setPixmap(rounded_pix(c["thumb"] if c else None, 56, 12, ((c["title"] or "♪")[:1].upper()) if c else "♪"))
            self._ckey = key


class TimerPinBody(QWidget):
    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.tp = ctl.window.timer
        self.setFixedWidth(210)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.time = QLabel("00:00")
        self.time.setObjectName("obig")
        self.sub = QLabel("")
        self.sub.setObjectName("osub")
        lay.addWidget(self.time)
        lay.addWidget(self.sub)
        row = QHBoxLayout()
        self.go = QPushButton("Старт")
        self.go.setObjectName("obtn")
        self.go.setCursor(Qt.PointingHandCursor)
        self.go.clicked.connect(self.tp.toggle)
        rs = QPushButton("Сброс")
        rs.setObjectName("oghost")
        rs.setCursor(Qt.PointingHandCursor)
        rs.clicked.connect(self.tp.reset)
        row.addWidget(self.go, 1)
        row.addWidget(rs)
        lay.addLayout(row)
        self.tp.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.time.setText(fmt_time(self.tp.value))
        self.sub.setText("осталось" if self.tp.mode == "timer" else "секундомер")
        self.go.setText(self.tp.b_go.text())


class StatsPinBody(QWidget):
    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.stats = StatsSampler()
        self.setFixedWidth(210)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        from PySide6.QtWidgets import QProgressBar
        self.l_cpu, self.l_ram = QLabel("CPU"), QLabel("RAM")
        self.b_cpu, self.b_ram = QProgressBar(), QProgressBar()
        for l, b in ((self.l_cpu, self.b_cpu), (self.l_ram, self.b_ram)):
            l.setObjectName("otext")
            b.setRange(0, 100)
            b.setTextVisible(False)
            lay.addWidget(l)
            lay.addWidget(b)
        self.t = QTimer(self)
        self.t.setInterval(1500)
        self.t.timeout.connect(self.refresh)
        self.t.start()
        self.refresh()

    def refresh(self):
        cpu, ram = self.stats.sample()
        self.b_cpu.setValue(int(cpu))
        self.b_ram.setValue(int(ram))
        self.l_cpu.setText(f"Процессор · {cpu:.0f}%")
        self.l_ram.setText(f"Память · {ram:.0f}%")


class RemindersPinBody(QWidget):
    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.rp = ctl.window.reminders
        self.setFixedWidth(280)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.lbl = QLabel("")
        self.lbl.setObjectName("otext")
        self.lbl.setWordWrap(True)
        lay.addWidget(self.lbl)
        self.t = QTimer(self)
        self.t.setInterval(1000)
        self.t.timeout.connect(self.refresh)
        self.t.start()
        self.refresh()

    def refresh(self):
        now = time.time()
        items = sorted(self.rp.items, key=lambda x: x["due"])[:4]
        if not items:
            self.lbl.setText("Напоминаний нет")
            return
        self.lbl.setText("\n".join(f"{fmt_time(r['due'] - now)}  ·  {r['text'][:34]}" for r in items))


class NotesPinBody(QWidget):
    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.setFixedSize(300, 170)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.edit = QPlainTextEdit()
        self.edit.setDocument(ctl.window.notes.edit.document())       # общий документ: правки видны в обоих местах
        lay.addWidget(self.edit)


# ───────────────────────────── панели ─────────────────────────────

def card_box(title: str | None = None) -> tuple[QFrame, QVBoxLayout]:
    f = QFrame()
    f.setObjectName("ocard")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(16, 14, 16, 14)
    lay.setSpacing(10)
    if title:
        t = QLabel(title)
        t.setObjectName("osub")
        lay.addWidget(t)
    return f, lay


class Ring(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(190, 190)
        self.frac = 0.0
        self.text = "00:00"
        self.sub = ""

    def set(self, frac: float, text: str, sub: str = ""):
        self.frac, self.text, self.sub = max(0.0, min(1.0, frac)), text, sub
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(14, 14, self.width() - 28, self.height() - 28)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 30), 10, Qt.SolidLine, Qt.RoundCap))
        p.drawEllipse(r)
        if self.frac > 0:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor("#5a2bff"))
            g.setColorAt(1, QColor("#ff2fa0"))
            p.setPen(QPen(QBrush(g), 10, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(r, 90 * 16, int(-360 * 16 * self.frac))
        f = QFont()
        f.setPixelSize(36)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("white"))
        p.drawText(QRectF(0, 0, self.width(), self.height() - (14 if self.sub else 0)), Qt.AlignCenter, self.text)
        if self.sub:
            f.setPixelSize(11)
            f.setBold(False)
            p.setFont(f)
            p.setPen(QColor(255, 255, 255, 130))
            p.drawText(QRectF(0, self.height() / 2 + 20, self.width(), 24), Qt.AlignHCenter | Qt.AlignTop, tr(self.sub))
        p.end()


class TimerPanel(QWidget):
    changed = Signal()

    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.ctl = ctl
        self.mode = "timer"                  # timer | stopwatch
        self.duration = 15 * 60.0
        self.value = self.duration           # остаток (timer) или прошло (stopwatch)
        self.running = False
        self._t0 = 0.0
        self._v0 = 0.0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        modes = QHBoxLayout()
        self.m_timer, self.m_sw = QPushButton("Таймер"), QPushButton("Секундомер")
        for b, k in ((self.m_timer, "timer"), (self.m_sw, "stopwatch")):
            b.setObjectName("oghost")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=k: self.set_mode(m))
            modes.addWidget(b)
        modes.addStretch(1)
        lay.addLayout(modes)

        box, bl = card_box()
        self.ring = Ring()
        bl.addWidget(self.ring, 0, Qt.AlignHCenter)
        self.presets = QWidget()
        pr = QHBoxLayout(self.presets)
        pr.setContentsMargins(0, 0, 0, 0)
        pr.setSpacing(6)
        for m in (5, 10, 15, 30, 60):
            b = QPushButton(f"{m} мин")
            b.setObjectName("oghost")
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, x=m: self.set_minutes(x))
            pr.addWidget(b)
        bl.addWidget(self.presets)
        self.custom = QWidget()
        cr = QHBoxLayout(self.custom)
        cr.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel("Своё время, мин:")
        lbl.setObjectName("osub")
        self.spin = QSpinBox()
        self.spin.setRange(1, 600)
        self.spin.setValue(15)
        self.spin.setButtonSymbols(QSpinBox.NoButtons)
        self.spin.setFixedWidth(80)
        self.spin.valueChanged.connect(self.set_minutes)
        cr.addWidget(lbl)
        cr.addWidget(self.spin)
        cr.addStretch(1)
        bl.addWidget(self.custom)
        ctrl = QHBoxLayout()
        self.b_go = QPushButton("Старт")
        self.b_go.setObjectName("obtn")
        self.b_go.setCursor(Qt.PointingHandCursor)
        self.b_go.clicked.connect(self.toggle)
        self.b_reset = QPushButton("Сброс")
        self.b_reset.setObjectName("oghost")
        self.b_reset.setCursor(Qt.PointingHandCursor)
        self.b_reset.clicked.connect(self.reset)
        ctrl.addWidget(self.b_go, 1)
        ctrl.addWidget(self.b_reset)
        bl.addLayout(ctrl)
        lay.addWidget(box)

        brk, bk = card_box("Напоминание о перерыве")
        row = QHBoxLayout()
        self.b_break = QPushButton("")
        self.b_break.setObjectName("oghost")
        self.b_break.setCursor(Qt.PointingHandCursor)
        self.b_break.clicked.connect(self.pick_break)
        row.addWidget(self.b_break)
        row.addStretch(1)
        bk.addLayout(row)
        note = QLabel("Пока играешь, раз в N минут всплывёт напоминание отдохнуть глазам.")
        note.setObjectName("osub")
        note.setWordWrap(True)
        bk.addWidget(note)
        lay.addWidget(brk)
        lay.addStretch(1)

        self.tick = QTimer(self)
        self.tick.setInterval(200)
        self.tick.timeout.connect(self._on_tick)
        self.set_mode("timer")
        self._update_break_btn()

    def set_mode(self, m: str):
        self.mode = m
        self.m_timer.setChecked(m == "timer")
        self.m_sw.setChecked(m == "stopwatch")
        self.presets.setVisible(m == "timer")
        self.custom.setVisible(m == "timer")
        self.reset()

    def set_minutes(self, m: int):
        if self.mode != "timer" or self.running:
            return
        self.duration = float(m) * 60
        self.value = self.duration
        self.spin.blockSignals(True)
        self.spin.setValue(int(m))
        self.spin.blockSignals(False)
        self._render()

    def toggle(self):
        if self.running:
            self.running = False
            self.tick.stop()
        else:
            if self.mode == "timer" and self.value <= 0:
                self.value = self.duration
            self.running = True
            self._t0, self._v0 = time.monotonic(), self.value
            self.tick.start()
        self._render()

    def reset(self):
        self.running = False
        self.tick.stop()
        self.value = self.duration if self.mode == "timer" else 0.0
        self._render()

    def _on_tick(self):
        el = time.monotonic() - self._t0
        if self.mode == "timer":
            self.value = max(0.0, self._v0 - el)
            if self.value <= 0:
                self.running = False
                self.tick.stop()
                QApplication.beep()
                self.ctl.toast("Таймер", f"Время вышло: {int(self.duration // 60)} мин")
        else:
            self.value = self._v0 + el
        self._render()

    def _render(self):
        if self.mode == "timer":
            self.ring.set(self.value / self.duration if self.duration else 0, fmt_time(self.value), "осталось")
        else:
            self.ring.set((self.value % 60) / 60.0 if self.value else 0, fmt_time(self.value), "секундомер")
        fresh = (self.mode == "timer" and self.value == self.duration) or (self.mode == "stopwatch" and self.value == 0)
        self.b_go.setText("Пауза" if self.running else ("Старт" if fresh else "Продолжить"))
        self.changed.emit()

    def pick_break(self):
        m = dark_menu(self)
        for v in BREAK_OPTIONS:
            a = m.addAction(("✓  " if v == self.ctl.break_min else "     ") + ("Выключено" if v == 0 else f"Каждые {v} мин"))
            a.triggered.connect(lambda _=False, x=v: (self.ctl.set_break(x), self._update_break_btn()))
        m.exec(self.b_break.mapToGlobal(QPoint(0, self.b_break.height() + 4)))

    def _update_break_btn(self):
        v = self.ctl.break_min
        self.b_break.setText("Выключено  ▾" if v == 0 else f"Каждые {v} мин  ▾")


class RemindersPanel(QWidget):
    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.ctl = ctl
        self.items: list[dict] = ctl.store.data.setdefault("reminders", [])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        box, bl = card_box("Новое напоминание")
        self.text = QLineEdit()
        self.text.setPlaceholderText("О чём напомнить?")
        bl.addWidget(self.text)
        mode = QHBoxLayout()
        self.b_in, self.b_at = QPushButton("Через"), QPushButton("Во сколько")
        for b, k in ((self.b_in, "in"), (self.b_at, "at")):
            b.setObjectName("oghost")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=k: self.set_mode(m))
            mode.addWidget(b)
        self.spin = QSpinBox()
        self.spin.setRange(1, 1440)
        self.spin.setValue(10)
        self.spin.setSuffix(tr(" мин"))
        self.spin.setButtonSymbols(QSpinBox.NoButtons)
        self.spin.setFixedWidth(96)
        self.time = QTimeEdit()
        self.time.setDisplayFormat("HH:mm")
        self.time.setButtonSymbols(QTimeEdit.NoButtons)
        self.time.setFixedWidth(84)
        mode.addWidget(self.spin)
        mode.addWidget(self.time)
        mode.addStretch(1)
        bl.addLayout(mode)
        add = QPushButton("  Добавить")
        add.setObjectName("obtn")
        add.setIcon(icon("plus", 16))
        add.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self.add)
        self.text.returnPressed.connect(self.add)
        bl.addWidget(add)
        lay.addWidget(box)

        self.list_host = QWidget()
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.setSpacing(8)
        self.empty = QLabel("Напоминаний пока нет.\nДобавь своё: оно появится поверх игры в нужный момент.")
        self.empty.setObjectName("osub")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.list_lay.addWidget(self.empty)
        self.list_lay.addStretch(1)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(self.list_host)
        lay.addWidget(sc, 1)

        self.labels: dict[str, QLabel] = {}
        self.set_mode("in")
        self.rebuild()
        self.tick = QTimer(self)
        self.tick.setInterval(1000)
        self.tick.timeout.connect(self._on_tick)
        self.tick.start()
        # напоминания, которые «прозвенели», пока лаунчер был закрыт
        QTimer.singleShot(2500, self._missed)

    def set_mode(self, m: str):
        self.mode = m
        self.b_in.setChecked(m == "in")
        self.b_at.setChecked(m == "at")
        self.spin.setVisible(m == "in")
        self.time.setVisible(m == "at")
        if m == "at":
            self.time.setTime((datetime.now() + timedelta(minutes=10)).time())

    def add(self):
        txt = self.text.text().strip() or "Напоминание"
        if self.mode == "in":
            due = time.time() + self.spin.value() * 60
        else:
            t = self.time.time()
            now = datetime.now()
            d = now.replace(hour=t.hour(), minute=t.minute(), second=0, microsecond=0)
            if d <= now:
                d += timedelta(days=1)
            due = d.timestamp()
        self.items.append({"id": uuid.uuid4().hex[:8], "text": txt, "due": due})
        self.items.sort(key=lambda x: x["due"])
        self.ctl.store.save()
        self.text.clear()
        self.rebuild()

    def remove(self, rid: str):
        self.items[:] = [x for x in self.items if x["id"] != rid]
        self.ctl.store.save()
        self.rebuild()

    def rebuild(self):
        self.labels.clear()
        while self.list_lay.count() > 2:
            it = self.list_lay.takeAt(1)
            if it.widget():
                it.widget().deleteLater()
        self.empty.setVisible(not self.items)
        for i, r in enumerate(self.items):
            row, rl = card_box()
            rl.setContentsMargins(14, 10, 8, 10)
            h = QHBoxLayout()
            col = QVBoxLayout()
            col.setSpacing(0)
            t = QLabel(r["text"])
            t.setObjectName("otext")
            t.setWordWrap(True)
            s = QLabel("")
            s.setObjectName("osub")
            self.labels[r["id"]] = s
            col.addWidget(t)
            col.addWidget(s)
            h.addLayout(col, 1)
            d = ibutton("close", 28, 13, tip="Удалить")
            d.clicked.connect(lambda _=False, x=r["id"]: self.remove(x))
            h.addWidget(d)
            rl.addLayout(h)
            self.list_lay.insertWidget(i + 1, row)
        self._labels_text()

    def _labels_text(self):
        now = time.time()
        for r in self.items:
            lb = self.labels.get(r["id"])
            if lb:
                left = r["due"] - now
                at = datetime.fromtimestamp(r["due"]).strftime("%H:%M")
                lb.setText(f"в {at}  ·  через {fmt_time(left)}" if left > 0 else "сейчас")

    def _on_tick(self):
        now = time.time()
        due = [r for r in self.items if r["due"] <= now]
        for r in due:
            self.ctl.toast("Напоминание", r["text"])
            QApplication.beep()
        if due:
            self.items[:] = [r for r in self.items if r["due"] > now]
            self.ctl.store.save()
            self.rebuild()
        elif self.items:
            self._labels_text()

    def _missed(self):
        now = time.time()
        miss = [r for r in self.items if r["due"] < now - 5]
        for r in miss:
            self.ctl.toast("Пропущенное напоминание", r["text"],
                           "было в " + datetime.fromtimestamp(r["due"]).strftime("%H:%M"))
        if miss:
            self.items[:] = [r for r in self.items if r not in miss]
            self.ctl.store.save()
            self.rebuild()


class NotesPanel(QWidget):
    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.ctl = ctl
        self.key = "_general"
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.head = QLabel("Заметки")
        self.head.setObjectName("osub")
        lay.addWidget(self.head)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("Заметки по игре: коды от дверей, билды, квесты, ссылки…\nСохраняются сами.")
        lay.addWidget(self.edit, 1)
        self._save = QTimer(self)
        self._save.setSingleShot(True)
        self._save.setInterval(600)
        self._save.timeout.connect(self.flush)
        self.edit.textChanged.connect(self._save.start)

    def set_game(self, key: str | None, title: str):
        self.flush()
        self.key = key or "_general"
        self.head.setText(f"Заметки · {title}" if key else "Общие заметки")
        self.edit.blockSignals(True)
        self.edit.setPlainText(self.ctl.store.data.setdefault("notes", {}).get(self.key, ""))
        self.edit.blockSignals(False)

    def flush(self):
        notes = self.ctl.store.data.setdefault("notes", {})
        txt = self.edit.toPlainText()
        if txt.strip():
            notes[self.key] = txt
        else:
            notes.pop(self.key, None)
        self.ctl.store.save()


class OverviewPanel(QWidget):
    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.ctl = ctl
        self.stats = StatsSampler()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        box, bl = card_box("Сейчас в игре")
        self.game = QLabel("—")
        self.game.setObjectName("ohead")
        self.game.setWordWrap(True)
        self.session = QLabel("00:00")
        self.session.setObjectName("obig")
        sub = QLabel("время сессии")
        sub.setObjectName("osub")
        bl.addWidget(self.game)
        bl.addWidget(self.session)
        bl.addWidget(sub)
        lay.addWidget(box)

        st, sl = card_box("Система")
        from PySide6.QtWidgets import QProgressBar
        self.cpu, self.ram = QProgressBar(), QProgressBar()
        self.cpu_l, self.ram_l = QLabel("Процессор"), QLabel("Память")
        for lbl, bar in ((self.cpu_l, self.cpu), (self.ram_l, self.ram)):
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            lbl.setObjectName("otext")
            sl.addWidget(lbl)
            sl.addWidget(bar)
        self.clock = QLabel("")
        self.clock.setObjectName("osub")
        sl.addWidget(self.clock)
        lay.addWidget(st)

        act = QHBoxLayout()
        shot = QPushButton("  Скриншот")
        shot.setObjectName("obtn")
        shot.setIcon(icon("camera", 16))
        shot.setCursor(Qt.PointingHandCursor)
        shot.clicked.connect(ctl.screenshot)
        back = QPushButton("Лаунчер")
        back.setObjectName("oghost")
        back.setCursor(Qt.PointingHandCursor)
        back.clicked.connect(ctl.show_launcher)
        act.addWidget(shot, 1)
        act.addWidget(back)
        lay.addLayout(act)
        self.keys = QLabel("")
        self.keys.setObjectName("osub")
        self.keys.setWordWrap(True)
        lay.addWidget(self.keys)
        lay.addStretch(1)

        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, e):
        self.refresh()
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def refresh(self):
        c = self.ctl
        self.game.setText(c.game_title or "Игра не выбрана")
        self.session.setText(fmt_time(time.time() - c.session_start, True) if c.session_start else "—")
        cpu, ram = self.stats.sample()
        self.cpu.setValue(int(cpu))
        self.ram.setValue(int(ram))
        self.cpu_l.setText(f"Процессор  ·  {cpu:.0f}%")
        self.ram_l.setText(f"Память  ·  {ram:.0f}%")
        self.clock.setText("Сейчас " + datetime.now().strftime("%H:%M"))
        self.keys.setText(f"Открыть/закрыть панель: {c.hotkey}   ·   Esc — закрыть")


GLOBAL_GAME = {"id": "_global", "title": "Все игры"}


class ScriptsPanel(QWidget):
    """Python-скрипты, привязанные к текущей игре: запуск/стоп, автозапуск при старте игры, добавить, создать."""

    def __init__(self, ctl: "OverlayController"):
        super().__init__()
        self.ctl = ctl
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.head = QLabel("Скрипты")
        self.head.setObjectName("osub")
        lay.addWidget(self.head)
        warn = QLabel("Скрипты шлют нажатия и движения мыши. В играх с античитом (Fortnite, Valorant…) это может "
                      "привести к бану: там их не включай.")
        warn.setObjectName("owarn")
        warn.setWordWrap(True)
        lay.addWidget(warn)
        self.host = QWidget()
        self.rows = QVBoxLayout(self.host)
        self.rows.setContentsMargins(0, 0, 0, 0)
        self.rows.setSpacing(6)
        self.rows.addStretch(1)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setWidget(self.host)
        lay.addWidget(sc, 1)
        bar = QHBoxLayout()
        add = QPushButton("Добавить .py")
        add.setObjectName("obtn")
        new = QPushButton("Новый  ▾")
        new.setObjectName("oghost")
        folder = QPushButton("Папка")
        folder.setObjectName("oghost")
        for b in (add, new, folder):
            b.setCursor(Qt.PointingHandCursor)
        add.clicked.connect(self.add_file)
        new.clicked.connect(lambda: self.new_menu(new))
        folder.clicked.connect(self.open_folder)
        bar.addWidget(add, 1)
        bar.addWidget(new)
        bar.addWidget(folder)
        lay.addLayout(bar)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(86)
        self.log.setPlaceholderText("Здесь появятся сообщения скриптов…")
        lay.addWidget(self.log)
        if ctl.scripts:
            ctl.scripts.changed.connect(self.refresh)
            ctl.scripts.log.connect(self.on_log)

    def on_log(self, name: str, text: str):
        self.log.appendPlainText(tr(f"{name}: {text}"))

    def showEvent(self, e):
        self.refresh()
        super().showEvent(e)

    def _g(self) -> dict:
        return self.ctl.game or GLOBAL_GAME

    def refresh(self):
        c = self.ctl
        g = self._g()
        while self.rows.count() > 1:
            it = self.rows.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        if not c.scripts:
            self.head.setText("Скрипты недоступны (нет scripting.py)")
            return
        glob = g["id"] == "_global"
        self.head.setText("Общие скрипты · запускаются вместе с любой игрой" if glob else f"Скрипты · {g['title']}")
        items = c.scripts.attached(g["id"])
        if not items:
            lbl = QLabel("Скриптов пока нет. «Новый» создаст из шаблона, «Добавить .py» подключит твой файл."
                         + ("" if glob else " Для скриптов на все игры сразу открой оверлей кнопкой в лаунчере без выбора игры."))
            lbl.setObjectName("osub")
            lbl.setWordWrap(True)
            self.rows.insertWidget(0, lbl)
        for i, it in enumerate(items):
            path = it["path"]
            running = c.scripts.is_running(path)
            box, bl = card_box()
            bl.setContentsMargins(12, 8, 8, 8)
            bl.setSpacing(6)
            top = QHBoxLayout()
            name = QLabel(("● " if running else "○ ") + Path(path).name)
            name.setObjectName("otext")
            name.setToolTip(path)
            top.addWidget(name, 1)
            rm = ibutton("close", 26, 12, tip="Отвязать от игры")
            rm.clicked.connect(lambda _=False, pp=path: c.scripts.detach(g["id"], pp))
            top.addWidget(rm)
            bl.addLayout(top)
            row = QHBoxLayout()
            run = QPushButton("Стоп" if running else "Запустить")
            run.setObjectName("obtn" if not running else "oghost")
            auto = QPushButton("Автозапуск: " + ("вкл" if it.get("auto") else "выкл"))
            auto.setObjectName("oghost")
            auto.setCheckable(True)
            auto.setChecked(bool(it.get("auto")))
            edit = QPushButton("Изменить")
            edit.setObjectName("oghost")
            for b in (run, auto, edit):
                b.setCursor(Qt.PointingHandCursor)
            run.clicked.connect(lambda _=False, pp=path, rn=running: c.scripts.stop(pp) if rn else c.scripts.start(g, pp))
            auto.clicked.connect(lambda chk, pp=path: c.scripts.set_auto(g["id"], pp, chk))
            edit.clicked.connect(lambda _=False, pp=path: self.edit_file(pp))
            row.addWidget(run)
            row.addWidget(auto)
            row.addWidget(edit)
            bl.addLayout(row)
            self.rows.insertWidget(i, box)

    def _need_game(self) -> bool:
        return True

    def add_file(self):
        if not self._need_game():
            return
        dlg = QFileDialog(self.window(), tr("Выбери скрипт Python"), str(scripts_dir()), "Python (*.py)")
        dlg.setWindowFlag(Qt.WindowStaysOnTopHint, True)
        dlg.setFileMode(QFileDialog.ExistingFile)
        if dlg.exec() and dlg.selectedFiles():
            self.ctl.scripts.attach(self._g()["id"], dlg.selectedFiles()[0], True)

    def new_menu(self, anchor: QWidget):
        if not self._need_game():
            return
        m = dark_menu(self)
        for key, (_f, label) in TEMPLATES.items():
            a = m.addAction(label)
            a.triggered.connect(lambda _=False, k=key: self.create(k))
        m.exec(anchor.mapToGlobal(QPoint(-180, anchor.height() + 4)))

    def create(self, kind: str):
        path = self.ctl.scripts.create(kind, self._g()["title"])
        self.ctl.scripts.attach(self._g()["id"], str(path), True)
        self.edit_file(str(path))

    def edit_file(self, path: str):
        try:
            if IS_WIN:
                subprocess.Popen(["notepad.exe", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError as ex:
            self.ctl.toast("Не открылось", str(ex))

    def open_folder(self):
        try:
            if IS_WIN:
                os.startfile(str(scripts_dir()))                                  # noqa: S606
            else:
                subprocess.Popen(["xdg-open", str(scripts_dir())])
        except OSError as ex:
            self.ctl.toast("Не открылось", str(ex))


# ───────────────────────────── окно оверлея ─────────────────────────────

TAB_PINS = ["stats", "timer", "reminders", "notes", None]      # какую вкладку закрепляет кнопка 📌


class OverlayWindow(QWidget):
    """Панель справа. Окно ровно по размеру панели (а не на весь экран): так оно лёгкое и не мешает игре."""
    PANEL_W = 452
    M = 14

    def __init__(self, ctl: "OverlayController"):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.ctl = ctl
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setStyleSheet(OVERLAY_QSS)
        self.setWindowTitle("Aurora Overlay")
        self.closing = False
        self._target = QPoint(0, 0)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(self.M, self.M, self.M, self.M)
        self.panel = QFrame()
        self.panel.setObjectName("opanel")
        self.panel.setFixedWidth(self.PANEL_W)
        outer.addWidget(self.panel)
        pl = QVBoxLayout(self.panel)
        pl.setContentsMargins(18, 16, 18, 16)
        pl.setSpacing(12)

        head = QHBoxLayout()
        logo = QLabel()
        if ctl.logo is not None:
            logo.setPixmap(ctl.logo.scaled(34, 26, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        head.addWidget(logo)
        col = QVBoxLayout()
        col.setSpacing(0)
        self.h_title = QLabel("Aurora Overlay")
        self.h_title.setObjectName("ohead")
        self.h_sub = QLabel("")
        self.h_sub.setObjectName("osub")
        col.addWidget(self.h_title)
        col.addWidget(self.h_sub)
        head.addLayout(col, 1)
        g = ibutton("gear", 34, 18, tip="Настройки оверлея")
        g.clicked.connect(self.settings_menu)
        x = ibutton("close", 34, 16, tip="Закрыть (Esc)")
        x.clicked.connect(self.close_overlay)
        head.addWidget(g)
        head.addWidget(x)
        pl.addLayout(head)

        self.player = PlayerCard(ctl)
        self.player.pinToggled.connect(lambda on: ctl.toggle_pin("player", on))
        pl.addWidget(self.player)

        tabs = QHBoxLayout()
        tabs.setSpacing(2)
        self.stack = QStackedWidget()
        self.tab_btns: list[QPushButton] = []
        self.overview = OverviewPanel(ctl)
        self.timer = TimerPanel(ctl)
        self.reminders = RemindersPanel(ctl)
        self.notes = NotesPanel(ctl)
        self.scripts_panel = ScriptsPanel(ctl)
        def scrolled(w: QWidget) -> QScrollArea:
            sa = QScrollArea()
            sa.setWidgetResizable(True)
            sa.setFrameShape(QFrame.NoFrame)
            sa.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            sa.setWidget(w)
            return sa
        self.stack.setMinimumHeight(180)
        for i, (name, w) in enumerate((("Обзор", scrolled(self.overview)), ("Таймер", scrolled(self.timer)),
                                       ("Напоминания", self.reminders), ("Заметки", self.notes),
                                       ("Скрипты", self.scripts_panel))):
            b = QPushButton(name)
            b.setObjectName("otab")
            b.setCheckable(True)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=i: self.go(k))
            tabs.addWidget(b)
            self.tab_btns.append(b)
            self.stack.addWidget(w)
        tabs.addStretch(1)
        self.pin_tab = ibutton("pin", 32, 16, tip="Закрепить эту вкладку поверх экрана")
        self.pin_tab.setCheckable(True)
        self.pin_tab.clicked.connect(self._pin_current)
        tabs.addWidget(self.pin_tab)
        pl.addLayout(tabs)
        pl.addWidget(self.stack, 1)

        # анимация появления: выезд справа + проявление
        self._a_pos = QPropertyAnimation(self, b"pos")
        self._a_op = QPropertyAnimation(self, b"windowOpacity")
        self._grp = QParallelAnimationGroup(self)
        self._grp.addAnimation(self._a_pos)
        self._grp.addAnimation(self._a_op)
        self._grp.finished.connect(self._anim_done)
        self._keep = QTimer(self)                       # пока открыт: держим окно сверху и курсор свободным
        self._keep.setInterval(700)
        self._keep.timeout.connect(self._keep_alive)
        self.go(0)

    # ── вкладки / закрепление
    def go(self, i: int):
        self.stack.setCurrentIndex(i)
        for k, b in enumerate(self.tab_btns):
            b.setChecked(k == i)
        self.sync_pin()

    def _pin_current(self):
        kind = TAB_PINS[self.stack.currentIndex()]
        if kind:
            self.ctl.toggle_pin(kind)
        self.sync_pin()

    def sync_pin(self):
        kind = TAB_PINS[self.stack.currentIndex()]
        self.pin_tab.setVisible(kind is not None)
        self.pin_tab.setChecked(bool(kind and self.ctl.is_pinned(kind)))
        self.player.btn_pin.blockSignals(True)
        self.player.btn_pin.setChecked(self.ctl.is_pinned("player"))
        self.player.btn_pin.blockSignals(False)

    def settings_menu(self):
        c = self.ctl
        m = dark_menu(self)
        h = m.addAction("Горячая клавиша")
        h.setEnabled(False)
        for combo in HOTKEY_PRESETS:
            a = m.addAction(("✓  " if combo == c.hotkey else "     ") + combo)
            a.triggered.connect(lambda _=False, x=combo: c.set_hotkey(x))
        m.addSeparator()
        a = m.addAction(("✓  " if c.notify_launch else "     ") + "Подсказка при запуске игры")
        a.triggered.connect(lambda: c.set_notify(not c.notify_launch))
        m.addSeparator()
        for code, name in (("ru", "Русский"), ("en", "English")):
            a = m.addAction(("✓  " if i18n.LANG == code else "     ") + name)
            a.triggered.connect(lambda _=False, cd=code: c.set_language(cd))
        m.addSeparator()
        a = m.addAction("Условия использования")
        a.triggered.connect(c.open_terms)
        a = m.addAction("Открыть лог оверлея")
        a.triggered.connect(lambda: os.startfile(str(LOG_PATH)) if IS_WIN and LOG_PATH.exists() else None)
        m.exec(self.mapToGlobal(QPoint(self.width() - 270, 76)))

    # ── показать / скрыть с анимацией
    def open_over(self, game_rect: QRect | None, title: str):
        c = self.ctl
        screen = QGuiApplication.primaryScreen()
        if game_rect is not None:                          # rect в физических пикселях, Qt ждёт логические
            d = screen.devicePixelRatio() or 1.0
            ctr = game_rect.center()
            screen = QGuiApplication.screenAt(QPoint(int(ctr.x() / d), int(ctr.y() / d))) or screen
        avail = screen.availableGeometry()                 # без панели задач: иначе окно вылезает за экран
        w = self.PANEL_W + 2 * self.M
        h = max(520, min(avail.height() - 16, 880))
        self.setFixedWidth(w)
        self.setMinimumHeight(min(h, 520))
        self.setMaximumHeight(h)
        self.resize(w, h)
        self._target = QPoint(avail.right() - w - 2, avail.top() + (avail.height() - h) // 2)
        self.h_title.setText(c.game_title or title or "Aurora Overlay")
        self.h_sub.setText(f"Aurora Overlay  ·  {c.hotkey}")
        self.notes.set_game(c.game_id, c.game_title)
        self.scripts_panel.refresh()
        self.sync_pin()
        self._grp.stop()
        self.closing = False
        if not self.isVisible():
            self.move(self._target + QPoint(110, 0))
            self.setWindowOpacity(0.0)
            self.show()
        self._a_pos.setDuration(260)
        self._a_pos.setEasingCurve(QEasingCurve.OutCubic)
        self._a_pos.setStartValue(self.pos())
        self._a_pos.setEndValue(self._target)
        self._a_op.setDuration(220)
        self._a_op.setStartValue(self.windowOpacity())
        self._a_op.setEndValue(1.0)
        self._grp.start()
        self.raise_()
        self.activateWindow()
        hw = int(self.winId())
        set_topmost(hw)
        free_cursor()
        force_foreground(hw)
        self._keep.start()
        olog("оверлей открыт")

    def close_overlay(self):
        if not self.isVisible() or self.closing:
            return
        self.closing = True
        self.notes.flush()
        self._grp.stop()
        self._a_pos.setDuration(180)
        self._a_pos.setEasingCurve(QEasingCurve.InCubic)
        self._a_pos.setStartValue(self.pos())
        self._a_pos.setEndValue(self._target + QPoint(110, 0))
        self._a_op.setDuration(160)
        self._a_op.setStartValue(self.windowOpacity())
        self._a_op.setEndValue(0.0)
        self._grp.start()

    def _anim_done(self):
        if self.closing:
            self.closing = False
            self._keep.stop()
            self.hide()
            self.ctl.return_to_game()
            olog("оверлей закрыт")

    def _keep_alive(self):
        if self.isVisible() and not self.closing:
            set_topmost(int(self.winId()))
            free_cursor()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close_overlay()
        else:
            super().keyPressEvent(e)


# ───────────────────────────── контроллер ─────────────────────────────

class OverlayController(QObject):
    """Единая точка входа для лаунчера."""
    pins_changed = Signal()
    lang_changed = Signal(str)

    def __init__(self, store, show_launcher_cb=None, logo: QPixmap | None = None):
        super().__init__()
        self.store = store
        self.logo = logo
        self._show_launcher = show_launcher_cb
        st = store.data.setdefault("settings", {})
        self.hotkey: str = st.get("hotkey", HOTKEY_PRESETS[0])
        self.notify_launch: bool = st.get("notify_launch", True)
        self.break_min: int = int(st.get("break_min", 0))
        self.sel_id: str | None = st.get("player_source")
        self.game: dict | None = None
        self.game_title = ""
        self.game_id: str | None = None
        self.session_start: float | None = None
        self._game_hwnd = 0
        self._next_break = 0.0
        self.sessions: list[dict] = []
        self.pins: dict[str, PinnedWindow] = {}

        self.media = MediaBackend()
        self.media.updated.connect(self._media_updated)
        self.media.start()
        self.scripts = ScriptManager(store) if SCRIPTS_OK else None
        if self.scripts:
            self.scripts.notify.connect(lambda t, x: self.toast(t, x))
        self.window = OverlayWindow(self)
        self.listener = HotkeyListener()
        self.listener.triggered.connect(self.on_hotkey)
        self._hotkey_ok = self.listener.set_combo(self.hotkey)
        olog(f"горячая клавиша {self.hotkey}: RegisterHotKey={'OK' if self.listener.ok else 'нет'}, опрос={'вкл' if self._hotkey_ok else 'выкл'}")
        if IS_WIN and not self.listener.ok:
            QTimer.singleShot(1500, lambda: self.toast("Горячая клавиша", f"{self.hotkey} занята другой программой "
                                                                           "(или запущена вторая копия лаунчера). Оверлей всё равно "
                                                                           "откроется; другую клавишу можно выбрать в ⚙ оверлея"))
        self._break_timer = QTimer(self)
        self._break_timer.setInterval(20000)
        self._break_timer.timeout.connect(self._break_check)
        self._break_timer.start()
        self._top_timer = QTimer(self)                  # закреплённые виджеты держим над окном игры
        self._top_timer.setInterval(1500)
        self._top_timer.timeout.connect(self._raise_pins)
        self._top_timer.start()
        QTimer.singleShot(300, self.restore_pins)

    # ── для лаунчера
    def game_launched(self, game: dict):
        self.game, self.game_title, self.game_id = game, game["title"], game["id"]
        self.session_start = time.time()
        if self.break_min:
            self._next_break = time.time() + self.break_min * 60
        if self.scripts:
            self.scripts.autorun(game)
        if self.notify_launch:
            QTimer.singleShot(3500, lambda: self.toast(
                "Aurora Overlay", f"Нажми {self.hotkey}, чтобы открыть панель оверлея"
                if self._hotkey_ok or not IS_WIN else "Оверлей доступен из лаунчера (кнопка «Оверлей»)",
                game["title"], 8000))

    def open_preview(self):
        self._game_hwnd = 0
        self.window.open_over(None, "")

    def open_scripts(self, game: dict):
        self.game, self.game_title, self.game_id = game, game["title"], game["id"]
        self._game_hwnd = 0
        self.window.open_over(None, "")
        self.window.go(4)

    def shutdown(self):
        try:
            self.window.notes.flush()
            if self.scripts:
                self.scripts.stop_all()
            self.listener.stop()
            self.media.stop()
            for w in list(self.pins.values()):
                w.hide()
        except Exception:                                                      # noqa: BLE001
            pass

    # ── внутреннее
    def toast(self, title: str, text: str, sub: str = "", ms: int = 7000):
        t = Toast.show_toast(title, text, sub, self.logo, ms)
        set_topmost(int(t.winId()))

    def _media_updated(self, sessions: list):
        self.sessions = sessions

    def on_hotkey(self, info):
        try:
            hwnd, title, x, y, w, h = info
            olog(f"on_hotkey: visible={self.window.isVisible()} closing={self.window.closing}")
            if self.window.isVisible() and not self.window.closing:
                self.window.close_overlay()
                return
            rect = QRect(x, y, w, h) if w > 0 and h > 0 else None
            self._game_hwnd = hwnd if rect is not None else 0
            self.window.open_over(rect, title)
        except Exception:                                                      # noqa: BLE001
            olog("on_hotkey упал:\n" + traceback.format_exc(limit=5))

    def return_to_game(self):
        if self._game_hwnd:
            force_foreground(self._game_hwnd)

    def show_launcher(self):
        self.window.hide()
        if self._show_launcher:
            self._show_launcher()

    def set_hotkey(self, combo: str):
        ok = self.listener.set_combo(combo)
        self.hotkey, self._hotkey_ok = combo, ok
        self.store.data.setdefault("settings", {})["hotkey"] = combo
        self.store.save()
        self.window.h_sub.setText(f"Aurora Overlay  ·  {combo}")
        if IS_WIN and not self.listener.ok:
            self.toast("Горячая клавиша", f"{combo} занята другой программой: оверлей всё равно откроется, "
                                          "но та программа тоже получит нажатие")
        else:
            self.toast("Горячая клавиша", f"Оверлей теперь открывается по {combo}")

    def set_language(self, lang: str):
        i18n.apply_language(lang, self.store)
        self.refresh_language()
        self.lang_changed.emit(i18n.LANG)

    def refresh_language(self):
        """Тексты, которые собираются кодом на лету, пересобираем под новый язык."""
        try:
            self.window.scripts_panel.refresh()
            self.window.player.set_state(self.sessions)
            self.window.reminders.rebuild()
            self.window.reminders.spin.setSuffix(tr(" мин"))
            self.window.timer._render()
            self.window.timer._update_break_btn()
        except Exception:                                                      # noqa: BLE001
            olog("refresh_language:\n" + traceback.format_exc(limit=3))

    def open_terms(self):
        f = ROOT / "TERMS.txt"
        try:
            if IS_WIN:
                os.startfile(str(f))                                              # noqa: S606
            else:
                subprocess.Popen(["xdg-open", str(f)])
        except OSError as ex:
            self.toast("Не открылось", str(ex))

    def set_notify(self, on: bool):
        self.notify_launch = on
        self.store.data.setdefault("settings", {})["notify_launch"] = on
        self.store.save()

    def set_break(self, minutes: int):
        self.break_min = minutes
        self._next_break = time.time() + minutes * 60 if minutes else 0.0
        self.store.data.setdefault("settings", {})["break_min"] = minutes
        self.store.save()

    def _break_check(self):
        if self.break_min and self._next_break and time.time() >= self._next_break:
            self._next_break = time.time() + self.break_min * 60
            self.toast("Пора отдохнуть", f"Ты в игре уже {fmt_time((time.time() - (self.session_start or time.time())), True)}. "
                                          "Встань, разомни шею и посмотри вдаль 20 секунд.")

    # ── закрепления
    def is_pinned(self, kind: str) -> bool:
        return kind in self.pins

    def _pin_store(self) -> dict:
        return self.store.data.setdefault("settings", {}).setdefault("pins", {})

    def toggle_pin(self, kind: str, on: bool | None = None):
        on = (kind not in self.pins) if on is None else on
        if on and kind not in self.pins:
            w = self._make_pin(kind)
            if w is None:
                return
            self.pins[kind] = w
            pos = self._pin_store().get(kind)
            if pos is None:
                geo = QGuiApplication.primaryScreen().geometry()
                n = len(self.pins) - 1
                pos = {"x": geo.right() - w.width() - 30 if kind == "player" else geo.left() + 30 + n * 24,
                       "y": geo.top() + 30 + (0 if kind == "player" else n * 40)}
            w.move(int(pos["x"]), int(pos["y"]))
            w.show()
            set_topmost(int(w.winId()))
            self._pin_store()[kind] = {"x": w.x(), "y": w.y()}
            self.store.save()
        elif not on and kind in self.pins:
            w = self.pins.pop(kind)
            w.hide()
            w.deleteLater()
            self._pin_store().pop(kind, None)
            self.store.save()
        self.pins_changed.emit()
        self.window.sync_pin()

    def _make_pin(self, kind: str) -> "PinnedWindow | None":
        try:
            bodies = {"player": PlayerPinBody, "timer": TimerPinBody, "stats": StatsPinBody,
                      "reminders": RemindersPinBody, "notes": NotesPinBody}
            body = bodies[kind](self)
            w = PinnedWindow(self, kind, body, focus=(kind == "notes"))
            w.adjustSize()
            return w
        except Exception:                                                      # noqa: BLE001
            olog("не удалось закрепить " + kind + ":\n" + traceback.format_exc(limit=3))
            return None

    def pin_moved(self, kind: str, pos: QPoint):
        self._pin_store()[kind] = {"x": pos.x(), "y": pos.y()}
        self.store.save()

    def restore_pins(self):
        for kind in list(self._pin_store()):
            if kind in PIN_KINDS and kind not in self.pins:
                self.toggle_pin(kind, True)

    def _raise_pins(self):
        for w in self.pins.values():
            if w.isVisible():
                set_topmost(int(w.winId()))

    def screenshot(self):
        self.window.close_overlay()
        QTimer.singleShot(600, self._grab)

    def _grab(self):
        try:
            scr = QGuiApplication.primaryScreen()
            d = Path.home() / "Pictures" / "Aurora Screenshots"
            d.mkdir(parents=True, exist_ok=True)
            safe = "".join(ch for ch in (self.game_title or "screen") if ch.isalnum() or ch in " _-")[:40].strip() or "screen"
            path = d / f"{safe} {datetime.now():%Y-%m-%d %H-%M-%S}.png"
            ok = scr.grabWindow(0).save(str(path), "PNG")
            self.toast("Скриншот сохранён" if ok else "Не удалось сохранить скриншот", str(path.name), str(d))
        except Exception:                                                      # noqa: BLE001
            olog("screenshot:\n" + traceback.format_exc(limit=3))
