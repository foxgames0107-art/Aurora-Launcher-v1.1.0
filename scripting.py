"""
Aurora Scripts — свои Python-скрипты к игре.

Скрипт привязывается к игре и (если включён «автозапуск») стартует вместе с ней. В скрипте доступен
готовый объект `aurora`, импортировать ничего не нужно:

    # «gg» одной кнопкой
    @aurora.on_key("f6")
    def gg():
        aurora.press("t")
        aurora.type_text("gg")
        aurora.press("enter")

Что есть в `aurora`:
  клавиатура   press(key) · key_down(key) · key_up(key) · hold(key, сек) · type_text("текст") · is_pressed(key)
  мышь         mouse_move(dx, dy) · click("left"|"right"|"middle") · mouse_down/up(btn) · scroll(n)
  события      on_key(key)            — функция вызывается при нажатии клавиши (можно как декоратор)
               toggle_loop(key, fn, interval)  — клавиша включает/выключает повтор fn (автокликер и т.п.)
               every(секунд, fn)      — повторять fn по таймеру
  игра         game_active()          — окно игры сейчас на переднем плане
               focus_title("Minecraft") — считать «игрой» окно, в заголовке которого есть этот текст
               wait_for_game(timeout)
  прочее       sleep(сек) · running · toast("текст") · log(...) · game (словарь с данными игры)

По умолчанию on_key/toggle_loop/every срабатывают ТОЛЬКО когда окно игры активно (only_in_game=False — везде).
Скрипты, которые шлют нажатия и движения мыши, в играх с античитом (Fortnite/EAC, Valorant, CS2 на VAC-серверах и др.)
могут привести к бану аккаунта. Для таких игр скрипты не включай.
"""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, Signal

try:
    import script_deps  # noqa: F401  (чтобы PyInstaller включил стандартные модули для пользовательских скриптов)
except ImportError:
    pass

IS_WIN = sys.platform.startswith("win")
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def scripts_dir() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    d = Path(base) / "AuroraLauncher" / "scripts"
    d.mkdir(parents=True, exist_ok=True)
    return d


class ScriptStop(BaseException):
    """Бросается в поток скрипта при остановке. BaseException, чтобы `except Exception` в скрипте её не глотал."""


# ───────────────────────────── ввод (Windows SendInput) ─────────────────────────────

VK = {"space": 0x20, "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08,
      "shift": 0x10, "ctrl": 0x11, "control": 0x11, "alt": 0x12, "capslock": 0x14,
      "lshift": 0xA0, "rshift": 0xA1, "lctrl": 0xA2, "rctrl": 0xA3, "lalt": 0xA4, "ralt": 0xA5,
      "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "insert": 0x2D, "delete": 0x2E,
      "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      "mouse1": 1, "lmb": 1, "left_mouse": 1, "mouse2": 2, "rmb": 2, "right_mouse": 2,
      "mouse3": 4, "mmb": 4, "middle_mouse": 4, "mouse4": 5, "mouse5": 6}
EXTENDED = {0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x24, 0x23, 0x21, 0x22, 0xA3, 0xA5}
MOUSE_BTN = {"left": (0x2, 0x4, 0), "right": (0x8, 0x10, 0), "middle": (0x20, 0x40, 0),
             "x1": (0x80, 0x100, 1), "x2": (0x80, 0x100, 2)}


def vk_of(key) -> int:
    if isinstance(key, int):
        return key
    k = str(key).strip().lower()
    if k in VK:
        return VK[k]
    if len(k) == 1 and k.isalnum():
        return ord(k.upper())
    if k.startswith("f") and k[1:].isdigit() and 1 <= int(k[1:]) <= 24:
        return 0x6F + int(k[1:])
    raise ValueError(f"неизвестная клавиша: {key!r}")


if IS_WIN:
    from ctypes import wintypes

    _u32 = ctypes.windll.user32
    _k32 = ctypes.windll.kernel32
    ULONG_PTR = ctypes.c_size_t

    class _MI(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _KI(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ULONG_PTR)]

    class _U(ctypes.Union):
        _fields_ = [("ki", _KI), ("mi", _MI)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _U)]

    def _send(inp: "_INPUT"):
        _u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))

    def _key_event(vk: int, down: bool):
        scan = _u32.MapVirtualKeyW(vk, 0)
        flags = 0x8 | (0 if down else 0x2) | (0x1 if vk in EXTENDED else 0)      # SCANCODE | KEYUP | EXTENDED
        i = _INPUT(1)
        i.u.ki = _KI(0, scan, flags, 0, 0)
        _send(i)

    def _unicode_char(ch: str):
        for up in (False, True):
            i = _INPUT(1)
            i.u.ki = _KI(0, ord(ch), 0x4 | (0x2 if up else 0), 0, 0)             # UNICODE
            _send(i)

    def _mouse_event(flags: int, dx=0, dy=0, data=0):
        i = _INPUT(0)
        i.u.mi = _MI(dx, dy, data, flags, 0, 0)
        _send(i)

    def key_state(vk: int) -> bool:
        return bool(_u32.GetAsyncKeyState(vk) & 0x8000)

    def foreground_info() -> tuple[str, str]:
        """(путь к exe, заголовок) окна на переднем плане."""
        try:
            hwnd = _u32.GetForegroundWindow()
            buf = ctypes.create_unicode_buffer(300)
            _u32.GetWindowTextW(hwnd, buf, 299)
            title = buf.value
            pid = wintypes.DWORD()
            _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            h = _k32.OpenProcess(0x1000, False, pid.value)                        # QUERY_LIMITED_INFORMATION
            path = ""
            if h:
                size = wintypes.DWORD(520)
                pb = ctypes.create_unicode_buffer(520)
                if _k32.QueryFullProcessImageNameW(h, 0, pb, ctypes.byref(size)):
                    path = pb.value
                _k32.CloseHandle(h)
            return path, title
        except Exception:                                                         # noqa: BLE001
            return "", ""
else:
    def _key_event(vk, down): pass                                                # noqa: E704
    def _unicode_char(ch): pass                                                   # noqa: E704
    def _mouse_event(flags, dx=0, dy=0, data=0): pass                             # noqa: E704
    def key_state(vk): return False                                               # noqa: E704
    def foreground_info(): return "", ""                                          # noqa: E704


# ───────────────────────────── объект `aurora` ─────────────────────────────

class _Handler:
    def __init__(self, kind, fn, key=None, vk=0, only_game=True, interval=0.05, repeat_every=0.0):
        self.kind, self.fn, self.key, self.vk = kind, fn, key, vk
        self.only_game, self.interval = only_game, interval
        self.prev = False
        self.busy = False
        self.on = False            # toggle_loop
        self.next = 0.0            # every


class Running:
    def __init__(self, path: str, game: dict):
        self.path, self.game = path, dict(game or {})
        self.name = Path(path).name
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self.handlers: list[_Handler] = []
        self.threads: list[threading.Thread] = []
        self.held: set[int] = set()
        self.title_filter = ""
        self.started = time.time()


class AuroraAPI:
    def __init__(self, run: Running, mgr: "ScriptManager"):
        self._r, self._m = run, mgr
        self.game = dict(run.game)

    # ── состояние
    @property
    def running(self) -> bool:
        return not self._r.stop.is_set()

    def sleep(self, seconds: float):
        end = time.monotonic() + max(0.0, seconds)
        while True:
            if self._r.stop.is_set():
                raise ScriptStop()
            left = end - time.monotonic()
            if left <= 0:
                return
            time.sleep(min(0.02, left))

    def log(self, *args):
        self._m.log.emit(self._r.name, " ".join(str(a) for a in args))

    print = log

    def toast(self, text: str, title: str = "Скрипт"):
        self._m.notify.emit(f"{title}: {self._r.name}", str(text))

    # ── игра
    def focus_title(self, text: str):
        self._r.title_filter = (text or "").lower()

    def game_active(self) -> bool:
        if not IS_WIN:
            return True
        path, title = foreground_info()
        if not path:
            return False
        low, g = path.lower(), self._r.game
        tf = self._r.title_filter
        if tf:
            return tf in title.lower()
        exe = (g.get("exe") or "").lower()
        inst = (g.get("install_dir") or "").lower().rstrip("\\/")
        gt = (g.get("title") or "").lower()
        known = False
        if exe:
            known = True
            if os.path.basename(exe) == os.path.basename(low) or low.startswith(os.path.dirname(exe).lower() + "\\"):
                return True
        if inst:
            known = True
            if low.startswith(inst + "\\"):
                return True
        if gt:
            if gt in title.lower():
                return True
        return not known and not gt

    def wait_for_game(self, timeout: float | None = None) -> bool:
        t0 = time.monotonic()
        while not self.game_active():
            if timeout is not None and time.monotonic() - t0 > timeout:
                return False
            self.sleep(0.25)
        return True

    # ── клавиатура
    def key_down(self, key):
        vk = vk_of(key)
        if vk in (1, 2, 4, 5, 6):
            self.mouse_down({1: "left", 2: "right", 4: "middle", 5: "x1", 6: "x2"}[vk])
        else:
            _key_event(vk, True)
        self._r.held.add(vk)

    def key_up(self, key):
        vk = vk_of(key)
        if vk in (1, 2, 4, 5, 6):
            self.mouse_up({1: "left", 2: "right", 4: "middle", 5: "x1", 6: "x2"}[vk])
        else:
            _key_event(vk, False)
        self._r.held.discard(vk)

    def press(self, key, hold: float = 0.03):
        self.key_down(key)
        self.sleep(hold)
        self.key_up(key)
        self.sleep(0.01)

    tap = press

    def hold(self, key, seconds: float):
        self.key_down(key)
        try:
            self.sleep(seconds)
        finally:
            self.key_up(key)

    def is_pressed(self, key) -> bool:
        return key_state(vk_of(key))

    def type_text(self, text: str, delay: float = 0.02):
        for ch in str(text):
            if self._r.stop.is_set():
                raise ScriptStop()
            low = ch.lower()
            if (low.isalnum() and ch.isascii() and ch == low) or ch == " ":
                self.press("space" if ch == " " else low, 0.012)
            else:
                _unicode_char(ch)
            self.sleep(delay)

    # ── мышь
    def mouse_move(self, dx: int, dy: int, steps: int = 1, delay: float = 0.0):
        """Относительное смещение (работает и в играх с «сырым» вводом). steps>1 — плавно."""
        steps = max(1, int(steps))
        sx = sy = 0
        for i in range(1, steps + 1):
            tx, ty = round(dx * i / steps), round(dy * i / steps)
            _mouse_event(0x1, tx - sx, ty - sy)
            sx, sy = tx, ty
            if delay:
                self.sleep(delay)

    def mouse_down(self, button: str = "left"):
        d, _, x = MOUSE_BTN[button]
        _mouse_event(d, data=x)

    def mouse_up(self, button: str = "left"):
        _, u, x = MOUSE_BTN[button]
        _mouse_event(u, data=x)

    def click(self, button: str = "left", hold: float = 0.03):
        self.mouse_down(button)
        self.sleep(hold)
        self.mouse_up(button)
        self.sleep(0.01)

    def scroll(self, n: int = 1):
        _mouse_event(0x800, data=ctypes.c_uint32(int(n) * 120).value)

    # ── события
    def on_key(self, key, fn=None, only_in_game: bool = True):
        def reg(f):
            self._r.handlers.append(_Handler("key", f, key, vk_of(key), only_in_game))
            return f
        return reg(fn) if fn is not None else reg

    hotkey = on_key

    def toggle_loop(self, key, fn=None, interval: float = 0.05, only_in_game: bool = True):
        def reg(f):
            self._r.handlers.append(_Handler("toggle", f, key, vk_of(key), only_in_game, interval))
            return f
        return reg(fn) if fn is not None else reg

    def every(self, seconds: float, fn=None, only_in_game: bool = True):
        def reg(f):
            h = _Handler("every", f, None, 0, only_in_game, float(seconds))
            h.next = time.monotonic() + seconds
            self._r.handlers.append(h)
            return f
        return reg(fn) if fn is not None else reg


# ───────────────────────────── менеджер ─────────────────────────────

TEMPLATES = {
    "gg": ("gg_chat.py", "«gg» в чат на одну кнопку"),
    "minecraft": ("minecraft_pillar.py", "Minecraft: вниз, взять блок, прыжок, поставить, вернуть прицел"),
    "autoclick": ("autoclicker.py", "Автокликер: клавиша включает/выключает"),
    "empty": ("empty.py", "Пустой скрипт"),
}


def _kill_thread(t: threading.Thread | None):
    if not t or not t.is_alive() or not t.ident:
        return
    try:
        ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(t.ident), ctypes.py_object(ScriptStop))
    except Exception:                                                              # noqa: BLE001
        pass


class ScriptManager(QObject):
    log = Signal(str, str)           # имя скрипта, строка
    notify = Signal(str, str)        # заголовок, текст (для всплывашки)
    changed = Signal()

    def __init__(self, store):
        super().__init__()
        self.store = store
        self.running: dict[str, Running] = {}

    # ── привязки к играм
    def _all(self) -> dict:
        return self.store.data.setdefault("scripts", {})

    def attached(self, game_id: str) -> list[dict]:
        return self._all().get(game_id, [])

    def attach(self, game_id: str, path: str, auto: bool = True):
        lst = self._all().setdefault(game_id, [])
        if not any(x["path"].lower() == path.lower() for x in lst):
            lst.append({"path": path, "auto": auto})
            self.store.save()
        self.changed.emit()

    def detach(self, game_id: str, path: str):
        lst = self._all().get(game_id, [])
        self._all()[game_id] = [x for x in lst if x["path"].lower() != path.lower()]
        self.stop(path)
        self.store.save()
        self.changed.emit()

    def set_auto(self, game_id: str, path: str, auto: bool):
        for x in self._all().get(game_id, []):
            if x["path"].lower() == path.lower():
                x["auto"] = auto
        self.store.save()
        self.changed.emit()

    def create(self, kind: str, game_title: str) -> Path:
        fname, _ = TEMPLATES.get(kind, TEMPLATES["empty"])
        src = ROOT / "examples" / fname
        safe = re.sub(r"[^\w\- ]+", "", game_title or "game").strip().replace(" ", "_")[:30] or "game"
        dst = scripts_dir() / f"{safe}_{Path(fname).stem}.py"
        i = 2
        while dst.exists():
            dst = scripts_dir() / f"{safe}_{Path(fname).stem}_{i}.py"
            i += 1
        if src.is_file():
            shutil.copyfile(src, dst)
        else:
            dst.write_text("# Скрипт Aurora. Доступен объект `aurora` (см. scripting.py).\n"
                           "@aurora.on_key('f6')\ndef hello():\n    aurora.toast('Привет!')\n", encoding="utf-8")
        return dst

    # ── запуск / остановка
    def is_running(self, path: str) -> bool:
        return path.lower() in self.running

    def start(self, game: dict, path: str):
        key = path.lower()
        if key in self.running:
            return
        if not Path(path).is_file():
            self.log.emit(Path(path).name, "файл не найден")
            return
        if game.get("id") == "_global":                   # общий скрипт без игры: срабатывает в любом окне
            game = {"id": "_global", "title": ""}
        r = Running(path, game)
        self.running[key] = r
        r.thread = threading.Thread(target=self._run, args=(r,), daemon=True, name=f"aurora-script-{r.name}")
        r.thread.start()
        self.changed.emit()

    def stop(self, path: str):
        r = self.running.get(path.lower())
        if not r:
            return
        r.stop.set()
        _kill_thread(r.thread)
        for t in list(r.threads):
            _kill_thread(t)

    def stop_all(self):
        for p in list(self.running):
            self.stop(self.running[p].path)

    def autorun(self, game: dict):
        for gid in (game["id"], "_global"):               # скрипты игры + общие («Все игры»)
            for x in self.attached(gid):
                if x.get("auto"):
                    self.start(game, x["path"])

    def _run(self, r: Running):
        api = AuroraAPI(r, self)
        self.log.emit(r.name, "запущен")
        try:
            src = Path(r.path).read_text(encoding="utf-8-sig")
            exec(compile(src, r.path, "exec"), {"__name__": "__aurora_script__", "__file__": r.path, "aurora": api})
            if r.handlers:
                self.log.emit(r.name, "жду события (клавиши/таймеры)…")
                self._event_loop(r, api)
        except ScriptStop:
            pass
        except BaseException:                                                      # noqa: BLE001
            tb = traceback.format_exc(limit=4)
            self.log.emit(r.name, "ОШИБКА:\n" + tb)
            self.notify.emit("Скрипт упал", f"{r.name}: {tb.strip().splitlines()[-1]}")
        finally:
            r.stop.set()
            for vk in list(r.held):                                                # отпускаем всё, что скрипт держал
                try:
                    if vk in (1, 2, 4, 5, 6):
                        api.mouse_up({1: "left", 2: "right", 4: "middle", 5: "x1", 6: "x2"}[vk])
                    else:
                        _key_event(vk, False)
                except Exception:                                                  # noqa: BLE001
                    pass
            self.running.pop(r.path.lower(), None)
            self.log.emit(r.name, "остановлен")
            self.changed.emit()

    def _spawn(self, r: Running, h: _Handler, loop: bool = False):
        def work():
            try:
                if loop:
                    while h.on and not r.stop.is_set():
                        h.fn()
                        time.sleep(h.interval)
                else:
                    h.fn()
            except ScriptStop:
                pass
            except BaseException:                                                  # noqa: BLE001
                self.log.emit(r.name, "ОШИБКА в обработчике:\n" + traceback.format_exc(limit=3))
            finally:
                h.busy = False
                if threading.current_thread() in r.threads:
                    r.threads.remove(threading.current_thread())
        h.busy = True
        t = threading.Thread(target=work, daemon=True)
        r.threads.append(t)
        t.start()

    def _event_loop(self, r: Running, api: AuroraAPI):
        while not r.stop.is_set():
            now = time.monotonic()
            for h in r.handlers:
                if h.kind == "every":
                    if now >= h.next and not h.busy and (not h.only_game or api.game_active()):
                        h.next = now + h.interval
                        self._spawn(r, h)
                    continue
                down = key_state(h.vk)
                if down and not h.prev:
                    if not h.only_game or api.game_active():
                        if h.kind == "key":
                            if not h.busy:
                                self._spawn(r, h)
                        else:                                                      # toggle
                            h.on = not h.on
                            self.log.emit(r.name, f"{h.key}: {'ВКЛ' if h.on else 'выкл'}")
                            if h.on and not h.busy:
                                self._spawn(r, h, loop=True)
                h.prev = down
            time.sleep(0.012)
