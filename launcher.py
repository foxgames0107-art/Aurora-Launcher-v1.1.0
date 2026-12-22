"""
Aurora Launcher — Python + Qt (PySide6).

Запуск:  py launcher.py        (или двойной клик по start.bat)
Нужно:   Python 3.9+ и одна библиотека:  pip install PySide6

Что умеет:
  • прозрачное окно без рамки + стеклянные панели (без «белеющего» hover)
  • скан Desktop / «Пуск» (.lnk/.url), Steam, Epic (в т.ч. новые .item-манифесты), GOG, Battle.net
  • значки магазинов вместо надписей (Steam, Epic Games, GOG, Battle.net, Торрент …)
  • ⚙ на карточке → сменить источник (например, Steam → Торрент); выбор сохраняется
  • кнопка «Добавить игру» (и перетаскивание .exe/.lnk/.url в окно)
  • вместо обычной загрузки — логотип лаунчера, который рисуется и стирается
"""

from __future__ import annotations

import json
import math
from collections import deque
import os
import re
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from pathlib import Path

from PySide6.QtCore import (Property, QElapsedTimer, QFileInfo, QObject, QPoint, QPointF, QPropertyAnimation, QRectF,
                            QSize, Qt, QThread, QTimer, QUrl, Signal)
from PySide6.QtGui import (QBrush, QColor, QFont, QIcon, QKeySequence, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF, QShortcut)
from PySide6.QtWidgets import QFileIconProvider
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkRequest
from PySide6.QtWidgets import (QApplication, QFileDialog, QFrame, QGraphicsDropShadowEffect, QGridLayout, QHBoxLayout, QScrollArea, QStackedLayout, QVBoxLayout, QWidget, QDialog)
import i18n
from i18n import QLabel, QLineEdit, QMenu, QPushButton, tr

IS_WIN = sys.platform.startswith("win")
try:
    from overlay import OverlayController
    OVERLAY_OK = True
except Exception as _ex:                         # noqa: BLE001  (оверлей необязателен: лаунчер работает и без него)
    OVERLAY_OK = False
    print("[overlay] недоступен:", _ex)
ACRYLIC = os.environ.get("AURORA_ACRYLIC") == "1"   # 1 = просить DWM размывать рабочий стол (Win11 22H2+)
ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))  # pyinstaller
WALLPAPER = ROOT / "assets" / "wallpaper.jpg"

CANCEL = threading.Event()      # ставится при закрытии окна: скан обрывается сразу

# ───────────────────────────── источники ─────────────────────────────

# (ключ, подпись) — порядок = порядок в меню смены источника
SOURCES = [
    ("steam", "Steam"),
    ("epic", "Epic Games"),
    ("gog", "GOG"),
    ("battlenet", "Battle.net"),
    ("discord", "Discord"),
    ("torrent", "Торрент"),
    ("shortcut", "Ярлык"),
    ("manual", "Другое"),
]
SOURCE_LABEL = dict(SOURCES, web="Веб")
STORE_SOURCES = {"steam", "epic", "gog", "battlenet"}   # у этих есть «свой» лаунчер (steam://, epic://…)
FOUND_RU = {
    "desktop": "с рабочего стола", "startmenu": "из меню «Пуск»", "steam": "библиотека Steam",
    "epic": "Epic Games", "epic-dir": "папка Epic Games", "gog": "GOG", "battlenet": "Battle.net",
    "manual": "добавлена вручную", "discord": "приложение",
}

# ───────────────────────────── хранилище ─────────────────────────────


def store_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "AuroraLauncher" / "library.json"


class Store:
    """Ручные правки пользователя: смена источника, скрытые игры, добавленные вручную.
    Лежит в %APPDATA%\\AuroraLauncher\\library.json и переживает пересканирование."""

    def __init__(self):
        self.data: dict = {"overrides": {}, "manual": []}
        self.load()

    def load(self):
        try:
            d = json.loads(store_path().read_text(encoding="utf-8"))
            if isinstance(d, dict):
                self.data.update(d)
                self.data["overrides"] = d.get("overrides") or {}
                self.data["manual"] = d.get("manual") or []
        except (OSError, ValueError):
            pass

    def save(self):
        try:
            p = store_path()
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(tmp, p)
        except OSError as ex:
            print("[store] не удалось сохранить:", ex)

    def override(self, gid: str) -> dict:
        return self.data["overrides"].get(gid) or {}

    def set_source(self, gid: str, source: str | None):
        o = self.data["overrides"].setdefault(gid, {})
        if source:
            o["source"] = source
        else:
            o.pop("source", None)
        if not o:
            self.data["overrides"].pop(gid, None)
        self.save()

    def set_title(self, gid: str, title: str | None):
        o = self.data["overrides"].setdefault(gid, {})
        if title:
            o["title"] = title
        else:
            o.pop("title", None)
        if not o:
            self.data["overrides"].pop(gid, None)
        self.save()

    def hide(self, gid: str):
        self.data["overrides"].setdefault(gid, {})["hidden"] = True
        self.data["manual"] = [g for g in self.data["manual"] if g["id"] != gid]
        self.save()

    def add_manual(self, game: dict):
        self.data["manual"] = [g for g in self.data["manual"] if g["id"] != game["id"]]
        self.data["manual"].append({k: v for k, v in game.items() if not k.startswith("base_")})
        o = self.data["overrides"].get(game["id"])
        if o:
            o.pop("hidden", None)
        self.save()


STORE = Store()


def _installer_lang() -> str | None:
    """Установщик пишет выбранный язык в %APPDATA%\\AuroraLauncher\\lang.txt (russian/english)."""
    try:
        t = (Path(os.environ.get("APPDATA") or "") / "AuroraLauncher" / "lang.txt").read_text(encoding="utf-8", errors="ignore").strip().lower()
        return "ru" if t.startswith("ru") else "en" if t else None
    except OSError:
        return None


i18n.set_lang(STORE.data.get("settings", {}).get("lang") or _installer_lang() or i18n.detect())


def apply_override(g: dict) -> dict:
    """Накладывает выбор пользователя на игру. Исходные source/url помним в base_*, чтобы можно было откатить."""
    base_src = g.setdefault("base_source", g["source"])
    base_url = g.setdefault("base_url", g.get("url"))
    base_title = g.setdefault("base_title", g["title"])
    g["title"] = STORE.override(g["id"]).get("title") or base_title
    new = STORE.override(g["id"]).get("source") or base_src
    g["source"] = new
    # steam://… осмысленно только пока это всё ещё Steam; у «торрента» его быть не должно
    keep_url = new == base_src or base_src not in STORE_SOURCES
    g["url"] = base_url if keep_url else None
    return g


LOGO_W, LOGO_H = 1021, 764
LOGO_PATHS = [
    "M229 752C248 746 264 735 274 720C277 717 287 698 298 678C318 639 354 568 371 535C377 524 382 514 382 514C382 512 140 513 133 514C114 519 105 528 86 562C79 576 66 599 58 614C33 660 14 697 12 701C4 724 22 750 48 754C49 755 89 755 136 755L222 754L229 752Z",
    "M974 754C998 747 1013 727 1012 702C1011 690 1013 694 973 624C963 606 952 588 950 582C947 578 942 570 940 566C937 561 933 553 930 548C922 534 902 500 894 486C890 479 879 460 870 443C860 426 847 403 840 391C833 379 825 365 822 360C818 352 807 333 780 286C766 260 752 236 738 210C732 200 726 189 724 185C722 181 717 173 714 166C710 160 700 140 690 123C681 106 671 86 668 80C649 43 620 21 579 12L570 10L508 10L446 10L438 12C403 20 374 40 356 68C354 73 347 86 341 96C329 120 307 160 289 194C282 206 263 240 248 270C232 299 218 324 217 326C216 327 209 340 201 354C194 369 182 390 176 400C170 412 166 421 166 421C166 422 223 422 292 422L418 422L425 406C457 343 491 278 493 276C499 269 509 268 516 274C521 277 517 270 564 363C608 451 648 531 690 618C694 626 701 641 706 652C722 684 729 699 732 706C743 730 764 748 787 753C796 756 966 756 974 754Z",
]

# ───────────────────────────── сканер ─────────────────────────────

def reg_read(path: str, name: str | None = None):
    """None -> сам ключ, name -> значение. Пробует 32- и 64-битные views."""
    if not IS_WIN:
        return None
    import winreg
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY, 0):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0,
                                winreg.KEY_READ | view) as k:
                if name is None:
                    return k
                return winreg.QueryValueEx(k, name)[0]
        except OSError:
            continue
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
            return winreg.QueryValueEx(k, name)[0] if name else k
    except OSError:
        return None


def reg_all(path: str) -> list[tuple[str, str]]:
    if not IS_WIN:
        return []
    import winreg
    out: list[tuple[str, str]] = []
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0,
                                winreg.KEY_READ | view) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    n, v = winreg.EnumValue(k, i)
                    if isinstance(v, str):
                        out.append((n, v))
        except OSError:
            continue
    return out


def reg_subkeys(path: str) -> list[str]:
    if not IS_WIN:
        return []
    import winreg
    out: list[str] = []
    for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path, 0,
                                winreg.KEY_READ | view) as k:
                for i in range(winreg.QueryInfoKey(k)[0]):
                    out.append(winreg.EnumKey(k, i))
        except OSError:
            continue
    return out


def read_lnk(path: Path) -> dict:
    """Мини-парсер MS-SHLLINK: цель, аргументы, папка запуска, иконка."""
    try:
        b = path.read_bytes()
    except OSError:
        return {}
    if len(b) < 76 or struct.unpack_from("<I", b, 0)[0] != 0x4C:
        return {}
    flags = struct.unpack_from("<I", b, 0x18)[0]
    uni = bool(flags & 0x80)
    p = 76
    res = {}

    def s16(off):
        return struct.unpack_from("<H", b, off)[0] if off + 2 <= len(b) else 0

    if flags & 0x01:                       # LinkTargetIDList
        p += 2 + s16(p)
    if flags & 0x02 and p + 20 <= len(b):  # TargetInfo
        li = struct.unpack_from("<I", b, p)[0]
        lif = struct.unpack_from("<I", b, p + 8)[0]
        lbp = struct.unpack_from("<I", b, p + 12)[0]
        cps = struct.unpack_from("<I", b, p + 16)[0]
        if lif & 1 and lbp >= 20 and lbp < li:
            res["target"] = cstr(b, p + lbp, uni)
        if lif & 2 and cps >= 20 and cps < li:
            res["suffix"] = cstr(b, p + cps, uni)
        p += li if li >= 20 else 0

    def rd(need):
        nonlocal p
        if not (flags & need) or p + 2 > len(b):
            return None
        n = s16(p)
        p += 2
        if not n:
            return ""
        step = n * 2 if uni else n
        raw = b[p:p + step]
        p += step
        return (raw.decode("utf-16-le", "ignore") if uni
                else raw.decode("cp866", "ignore")).strip("\x00").strip()

    res["name"] = rd(0x04)
    res["rel"] = rd(0x08)
    res["wd"] = rd(0x10)
    res["args"] = rd(0x20)
    res["icon"] = rd(0x40)
    return {k: v for k, v in res.items() if v}


def cstr(b: bytes, at: int, uni_guess: bool) -> str:
    end = b.find(b"\x00\x00", at)
    if uni_guess and 0 < end - at < 600 and (end - at) % 2 == 0:
        s = b[at:end].decode("utf-16-le", "ignore").strip()
        if s:
            return s
    end = b.find(b"\x00", at)
    return b[at:end if end > 0 else len(b)].decode("cp866", "ignore").strip()


def read_url_file(path: Path) -> dict:
    try:
        txt = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return {}
    out = {}
    for line in txt.splitlines():
        if "=" in line and not line.strip().startswith("["):
            k, v = line.split("=", 1)
            out[k.strip().lower()] = v.strip()
    return {"url": out.get("urls") or out.get("url"), "icon": out.get("iconfile")}


JUNK = ("unins", "vcredist", "directx", "readme", "website", "support", "update", "redist")
UTIL = ("chrome", "msedge", "firefox", "spotify", "discord", "telegram", "zoom", "vlc",
        "code", "idea", "photoshop", "blender", "teamviewer", "anydesk", "ccleaner",
        "logitech", "razer", "nvidia", "geforce", "control panel", "cmd", "powershell",
        "vpn", "utorrent", "winrar", "onenote", "outlook", "word", "excel", "teams")
MARKERS = ("steam_appid.txt", "win64", "binaries", "engine", "content", "data", "media",
           "movies", "redist", "savedgames")


def game_score(name: str, exe: str | None) -> float:
    n = (name or "").lower()
    s = 0.2
    if any(j in n for j in JUNK):
        s -= 1.0
    if any(u in n for u in UTIL):
        s -= 0.85
    if exe and os.path.isfile(exe):
        mb = os.path.getsize(exe) / 1048576
        s += 0.45 if mb > 50 else 0.35 if mb > 10 else 0.2 if mb > 3 else -0.15
        d = Path(exe).parent
        try:
            kids = [x.name.lower() for x in d.iterdir()][:40]
        except OSError:
            kids = []
        s += 0.14 * min(3, sum(any(m in k for m in MARKERS) for k in kids))
        if any(k.endswith(".unityplayer.dll") for k in kids):
            s += 0.3
    return max(-1.0, min(1.0, s))


def walk_exes(folder: Path, max_depth: int = 4, cap: int = 1200):
    """Свой обход: режет мусорные папки, не падает на Access Denied, ограничен по глубине."""
    SKIP = ("redist", "_commonredist", "directx", "dotnet", "crashes", "screenshots",
            "saved", "saves", ".git", "node_modules", "thirdparty", "third-party",
            "tools", "benchmark", "videocaptures", "workshop", "steamapps")
    stack = [(folder, 0)]
    seen = 0
    while stack:
        if CANCEL.is_set():
            return
        d, depth = stack.pop()
        if depth > max_depth:
            continue
        try:
            kids = list(d.iterdir())
        except OSError:
            continue
        for x in kids:
            try:
                if x.is_dir():
                    if x.name.lower().startswith(".") or any(k in x.name.lower() for k in SKIP):
                        continue
                    stack.append((x, depth + 1))
                elif x.suffix.lower() == ".exe":
                    seen += 1
                    yield x
                    if seen >= cap:
                        return
            except OSError:
                continue


def pick_exe(folder: Path, title: str) -> str | None:
    if not folder.is_dir():
        return None
    norm = lambda x: re.sub(r"[\s_\-.]", "", (x or "").lower())
    want = norm(title)
    best, best_rank = None, -9e9
    for p in walk_exes(folder):
        low = str(p).lower()
        if any(j in low for j in ("unins", "redist", "directx", "dxsetup", "vc_redist", "crash")):
            continue
        try:
            mb = p.stat().st_size / 1048576
        except OSError:
            continue
        if mb < 0.5:
            continue
        rank = max(0.0, math.log10(mb)) * 0.35
        st = norm(p.stem)
        if st and (st in want or want in st):
            rank += 1.4
        if norm(folder.name) == st:
            rank += 0.8
        if any(b in low for b in ("\\win64", "\\binaries", "\\x64")):
            rank += 0.5
        if any(b in st for b in ("launcher", "setup", "unins", "prereq", "vortex", "_ue")):
            rank -= 1.6
        if rank > best_rank:
            best, best_rank = str(p), rank
    return best


def scan_shortcuts(kinds=("desktop", "startmenu")) -> list[dict]:
    dirs = []
    up = Path.home()
    for c in (up / "Desktop", Path(os.environ.get("OneDrive", "")) / "Desktop",
              Path(os.environ.get("PUBLIC", "")) / "Desktop"):
        if str(c) and c.is_dir():
            dirs.append(c)
    for env in ("ProgramData", "APPDATA"):
        base = Path(os.environ.get(env, ""))
        if str(base):
            d = base / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            if d.is_dir():
                dirs.append(d)

    games = []
    for base in dirs:
        via = "desktop" if base.name.lower() in ("desktop",) else "startmenu"
        if via not in kinds or CANCEL.is_set():
            continue
        for p in base.rglob("*"):
            if not p.is_file() or len(p.relative_to(base).parts) > 3:
                continue
            ext = p.suffix.lower()
            if ext == ".lnk":
                i = read_lnk(p)
                target = (i.get("target") or "").strip()
                if target and not os.path.isabs(target):
                    target = str(p.parent / target)
                if not (target and os.path.isfile(target)):
                    rel = i.get("rel")
                    target = str(p.parent / rel) if rel and (p.parent / rel).is_file() else None
                name = Path(p).stem
                sc = game_score(name, target)
                # Рабочий стол курирует сам пользователь: ярлык без мусорной метки = игра.
                # В «Пуске» мусораmuch больше, там порог строгий.
                floor = 0.2 if via == "desktop" else 0.45
                if sc < floor:
                    continue
                games.append(dict(id=f"sc:{p.name.lower()}", title=name, source="shortcut",
                                  found=via, exe=target, args=i.get("args"),
                                  wd=i.get("wd") or (str(Path(target).parent) if target else None),
                                  url=None, score=sc, cover=None, installed=bool(target)))
            elif ext == ".url":
                i = read_url_file(p)
                u = i.get("url") or ""
                if not u.startswith("http"):
                    continue
                games.append(dict(id=f"url:{u}", title=p.stem, source="web", found=via,
                                  exe=None, args=None, wd=None, url=u,
                                  score=0.9 if any(d in u for d in
                                                   ("roblox", "itch.io", "steampowered",
                                                    "epicgames", "battle.net", "minecraft")) else 0.3,
                                  cover=None, installed=True))
    return games


def fixed_drives() -> list[str]:
    """Только локальные жёсткие диски. Сетевые, CD и пустые карт-ридеры раньше подвешивали скан навечно."""
    if not IS_WIN:
        return []
    import ctypes
    try:
        mask = ctypes.windll.kernel32.GetLogicalDrives()
        out = []
        for i in range(26):
            if mask >> i & 1:
                root = chr(65 + i) + ":\\"
                if ctypes.windll.kernel32.GetDriveTypeW(root) == 3:      # DRIVE_FIXED
                    out.append(root)
        return out
    except Exception:
        return []


_ROOTS_MEMO: list[Path] | None = None


def extra_game_roots() -> list[Path]:
    global _ROOTS_MEMO
    if _ROOTS_MEMO is None:
        _ROOTS_MEMO = _extra_game_roots()
    return _ROOTS_MEMO


def _extra_game_roots() -> list[Path]:
    r"""Папки библиотек, которых нет в реестре: D:\SteamLibrary, E:\Epic Games и пр."""
    hits: list[Path] = []
    for drv in fixed_drives():
        root = Path(drv)
        if not root.is_dir():
            continue
        try:
            kids = [x for x in root.iterdir() if x.is_dir()]
        except OSError:
            continue
        for d in kids:
            low = d.name.lower()
            if (d / "steamapps").is_dir() or (d / "steam.exe").is_file():
                hits.append(d)
            elif "epic" in low or "games" in low or "steam" in low:
                try:
                    for sub in d.iterdir():
                        if sub.is_dir() and ((sub / "steamapps").is_dir()
                                             or "epic games" in sub.name.lower()):
                            hits.append(sub)
                except OSError:
                    pass
        if len(hits) > 24:
            break
    return hits


def _winreg_value(hive_name: str, path: str, name: str | None = None, view: int = 0):
    """Значение из реестра или None (HKCU/HKLM/HKCR, 32/64-битный вид)."""
    if not IS_WIN:
        return None
    try:
        import winreg
        hive = {"HKCU": winreg.HKEY_CURRENT_USER, "HKLM": winreg.HKEY_LOCAL_MACHINE,
                "HKCR": winreg.HKEY_CLASSES_ROOT}[hive_name]
        with winreg.OpenKey(hive, path, 0, winreg.KEY_READ | view) as k:
            return winreg.QueryValueEx(k, name or "")[0]
    except (OSError, ImportError):
        return None


def steam_root_candidates() -> list[Path]:
    """Где может лежать Steam: реестр (4 места), протокол steam://, Program Files, диски. Берём только существующие."""
    import itertools
    raw: list[str] = []
    v = _winreg_value("HKCU", r"Software\Valve\Steam", "SteamPath")
    if v:
        raw.append(str(v))
    v = _winreg_value("HKCU", r"Software\Valve\Steam", "SteamExe")
    if v:
        raw.append(str(Path(str(v)).parent))
    if IS_WIN:
        import winreg
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            v = _winreg_value("HKLM", r"SOFTWARE\Valve\Steam", "InstallPath", view)
            if v:
                raw.append(str(v))
    cmd = _winreg_value("HKCR", r"steam\Shell\Open\Command")           # "C:\...\steam.exe" -- "%1"
    if cmd:
        m = re.match(r'\s*"?([^"]*?steam\.exe)', str(cmd), re.I)
        if m:
            raw.append(str(Path(m.group(1)).parent))
    for env in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(env):
            raw.append(str(Path(os.environ[env]) / "Steam"))
    raw.append(r"C:\Program Files (x86)\Steam")
    for drv, rel in itertools.product(fixed_drives(), ("Steam", r"Program Files (x86)\Steam", r"Program Files\Steam",
                                                       r"Games\Steam", "SteamLibrary")):
        raw.append(str(Path(drv) / rel))
    out, seen = [], set()
    for r_ in raw:
        try:
            p = Path(r_.replace("/", os.sep))
            k = str(p).lower().rstrip("\\/")
            if k not in seen and p.is_dir():
                seen.add(k)
                out.append(p)
        except OSError:
            continue
    return out


def steam_library_dirs() -> list[Path]:
    """Все папки-библиотеки Steam (где есть steamapps): основная + из libraryfolders.vdf + найденные на дисках."""
    libs: list[Path] = []
    for root in steam_root_candidates():
        libs.append(root)
        for vdf in (root / "config" / "libraryfolders.vdf", root / "steamapps" / "libraryfolders.vdf"):
            try:
                txt = vdf.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for m in re.findall(r'"path"\s+"([^"]+)"', txt) + re.findall(r'"\d+"\s+"([A-Za-z]:[^"]+)"', txt):
                libs.append(Path(m.replace("\\\\", "\\")))
    libs += extra_game_roots()
    out, seen = [], set()
    for lib in libs:
        try:
            k = str(lib).lower().rstrip("\\/")
            if k not in seen and (lib / "steamapps").is_dir():
                seen.add(k)
                out.append(lib)
        except OSError:
            continue
    return out


def steam_games(quick: bool = False) -> list[dict]:
    out: list[dict] = []
    seen_ids: set[str] = set()
    for lib in steam_library_dirs():
        apps = lib / "steamapps"
        try:
            manifests = list(apps.glob("appmanifest_*.acf"))
        except OSError as ex:
            SCAN_LOG.append(f"Steam: не читается {apps}: {ex}")
            continue
        for f in manifests:
            try:                                          # один плохой файл не должен ронять весь список
                txt = f.read_text(encoding="utf-8", errors="ignore")
                g = lambda k: (re.findall(rf'"{k}"\s+"([^"]+)"', txt) or [None])[0]
                aid, name, inst = g("appid"), g("name"), g("installdir")
                if not (aid and name) or aid in seen_ids:
                    continue
                seen_ids.add(aid)
                common = apps / "common" / (inst or "")
                has_dir = common.is_dir()
                exe = None
                if not quick and has_dir:
                    try:
                        exe = pick_exe(common, name)
                    except OSError:
                        exe = None
                out.append(dict(id=f"steam:{aid}", title=name, source="steam", found="steam",
                                exe=exe, args=None, wd=str(Path(exe).parent) if exe else None,
                                url=f"steam://run/{aid}", score=1.0,
                                cover=f"https://cdn.cloudflare.steamstatic.com/steam/apps/{aid}/library_600x900.jpg",
                                installed=has_dir, appid=aid,
                                install_dir=str(common) if has_dir else None))
            except Exception as ex:                       # noqa: BLE001
                SCAN_LOG.append(f"Steam: {f.name}: {type(ex).__name__}: {ex}")
    return out


def fill_exes(games: list[dict]):
    """Медленная часть Steam-скана (поиск .exe в папках игр) — отдельно, чтобы список показать сразу."""
    for g in games:
        if CANCEL.is_set():
            return
        d = g.get("install_dir")
        if d and not g.get("exe"):
            exe = pick_exe(Path(d), g["title"])
            if exe:
                g["exe"], g["wd"] = exe, str(Path(exe).parent)




# ───────────────────────────── Epic Games ─────────────────────────────


def epic_dirs() -> list[Path]:
    """Папки «Epic Games» на ВСЕХ дисках (не только C:)."""
    hits: list[Path] = []
    for drv in fixed_drives():
        for rel in ("Program Files\\Epic Games", "Program Files (x86)\\Epic Games",
                    "Epic Games", "Games\\Epic Games", "Games\\Epic"):
            p = Path(drv) / rel
            if p.is_dir() and p not in hits:
                hits.append(p)
    for base in extra_game_roots():
        if "epic" in base.name.lower() and base.is_dir() and base not in hits:
            hits.append(base)
    return hits


def _epic_read(path: Path) -> dict | None:
    """Манифест Epic: современный .item = JSON (иногда с BOM), старый .manifest = JSON или XML."""
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    txt = None
    for enc in ("utf-8-sig", "utf-16"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if txt is None:
        txt = raw.decode("utf-8", "ignore")
    try:
        d = json.loads(txt)
        return d if isinstance(d, dict) else None
    except ValueError:
        pass
    out = {}
    for k in ("AppName", "FriendlyName", "DisplayName", "InstallLocation", "LaunchExecutable",
              "CatalogNamespace", "CatalogItemId"):
        m = re.search(rf"<{k}>(.*?)</{k}>", txt, re.S)
        if m:
            out[k] = m.group(1)
    return out or None


def epic_games() -> list[dict]:
    out: list[dict] = []
    seen_app: set[str] = set()
    seen_dir: set[str] = set()
    bad_title = re.compile(r"\b(launcher|prerequisites?|directx)\b", re.I)

    def add(app: str, title: str, loc: str, exe_rel: str = "", ns: str = "", item: str = ""):
        if not app or app.lower() in seen_app or bad_title.search(title or ""):
            return
        install = Path(loc) if loc else None
        ok = bool(install and install.is_dir())
        exe = None
        if ok:
            if exe_rel:
                j = install.joinpath(*[x for x in re.split(r"[\\/]", exe_rel) if x])
                exe = str(j) if j.is_file() else None
            exe = exe or pick_exe(install, title)
        seen_app.add(app.lower())
        if loc:
            seen_dir.add(str(install).lower().rstrip("\\/"))
        url = (f"com.epicgames.launcher://apps/{ns}%3A{item}%3A{app}?action=launch&silent=true"
               if ns and item else f"com.epicgames.launcher://apps/{app}?action=launch&silent=true")
        out.append(dict(id=f"epic:{app.lower()}", title=title or app, source="epic", found="epic",
                        exe=exe, args=None, wd=str(Path(exe).parent) if exe else None,
                        url=url, score=1.0, cover=None, installed=ok,
                        install_dir=str(install) if loc else None))

    pd = Path(os.environ.get("ProgramData") or r"C:\ProgramData")

    # 1) манифесты лаунчера: *.item (новые версии) и *.manifest (старые)
    mdir = pd / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"
    if mdir.is_dir():
        for f in sorted(mdir.iterdir()):
            if f.suffix.lower() not in (".item", ".manifest"):
                continue
            d = _epic_read(f)
            if not d:
                continue
            app = str(d.get("AppName") or "")
            main = d.get("MainGameAppName")
            if main and str(main) != app:                    # DLC / дополнения
                continue
            cats = [str(c).lower() for c in (d.get("AppCategories") or []) if c]
            if any(c in ("addons", "plugins", "launcher") for c in cats):
                continue
            add(app, str(d.get("DisplayName") or d.get("FriendlyName") or app),
                str(d.get("InstallLocation") or ""), str(d.get("LaunchExecutable") or ""),
                str(d.get("CatalogNamespace") or ""), str(d.get("CatalogItemId") or ""))

    # 2) LauncherInstalled.dat — второй независимый список установленных игр
    dat = pd / "Epic" / "UnrealEngineLauncher" / "LauncherInstalled.dat"
    try:
        lst = json.loads(dat.read_text(encoding="utf-8-sig")).get("InstallationList") or []
    except (OSError, ValueError, AttributeError):
        lst = []
    for e in lst:
        loc = str(e.get("InstallLocation") or "")
        app = str(e.get("AppName") or "")
        if app and loc and not app.lower().startswith("ue_"):
            add(app, Path(loc).name, loc, ns=str(e.get("NamespaceId") or ""),
                item=str(e.get("ItemId") or ""))

    # 3) папки Epic Games на любых дисках: игры, которых нет в манифестах
    for base in epic_dirs():
        try:
            subs = [x for x in base.iterdir() if x.is_dir()]
        except OSError:
            continue
        for sub in subs:
            low = sub.name.lower()
            if low.startswith(".") or low in ("directxredist", "launcher") or \
                    str(sub).lower().rstrip("\\/") in seen_dir:
                continue
            exe = pick_exe(sub, sub.name)
            if not exe or game_score(sub.name, exe) < 0.4:
                continue
            seen_dir.add(str(sub).lower().rstrip("\\/"))
            out.append(dict(id=f"epicdir:{low}", title=sub.name, source="epic", found="epic-dir",
                            exe=exe, args=None, wd=str(Path(exe).parent), url=None, score=0.85,
                            cover=None, installed=True))
    return out


def gog_games() -> list[dict]:
    out = []
    for sub in reg_subkeys(r"SOFTWARE\GOG.com\Games"):
        base = rf"SOFTWARE\GOG.com\Games\{sub}"
        title = reg_read(base, "TITLE")
        path = reg_read(base, "PATH")
        if not (title and path):
            continue
        exe = pick_exe(Path(path), title)
        out.append(dict(id=f"gog:{sub}", title=title, source="gog", found="gog", exe=exe,
                        args=None, wd=str(Path(exe).parent) if exe else path,
                        url=None, score=1.0, cover=None, installed=Path(path).is_dir()))
    return out


def bnet_games() -> list[dict]:
    codes = dict(reg_all(r"SOFTWARE\Battle.net\Configuration"))
    names = {"WoW": "World of Warcraft", "S1": "WoW Classic", "S2": "StarCraft II",
             "Pro": "Overwatch", "WTCG": "Hearthstone", "VIP": "Diablo III",
             "D4": "Diablo IV", "HEROES": "Heroes of the Storm"}
    launcher = next((p for p in (r"C:\Program Files\Battle.net\Battle.net.exe",
                                 r"C:\Program Files (x86)\Battle.net\Battle.net.exe")
                     if os.path.isfile(p)), None)
    out = []
    for code, path in codes.items():
        if not (path and Path(path).is_dir() and code.isupper()):
            continue
        title = names.get(code, code)
        game_exe = pick_exe(Path(path), title)
        out.append(dict(id=f"bnet:{code.lower()}", title=title, source="battlenet",
                        found="battlenet",
                        exe=launcher or game_exe, args=f'--exec="launch {code}"' if launcher else None,
                        wd=str(Path(game_exe).parent) if game_exe else path, url=None,
                        score=1.0, cover=None, installed=True))
    return out


def _safe(fn, log: list[str]) -> list[dict]:
    try:
        r = fn()
        return r or []
    except Exception as ex:
        log.append(f"{getattr(fn, '__name__', 'scan')}: {type(ex).__name__}: {ex}")
        return []


def identify_store(path: str) -> dict | None:
    """По пути к .exe понимает, из какого магазина игра: тогда её надо запускать через магазин (Fortnite и т.п.)."""
    if not path:
        return None
    try:
        p = Path(path)
        parts = [x.lower() for x in p.parts]
        if "steamapps" in parts:                                       # …\steamapps\common\<папка>\…
            i = parts.index("steamapps")
            if len(parts) > i + 2 and parts[i + 1] == "common":
                lib, folder = Path(*p.parts[: i + 1]), p.parts[i + 2]
                for acf in lib.glob("appmanifest_*.acf"):
                    txt = acf.read_text(encoding="utf-8", errors="ignore")
                    inst = re.search(r'"installdir"\s+"([^"]*)"', txt)
                    aid = re.search(r'"appid"\s+"(\d+)"', txt)
                    name = re.search(r'"name"\s+"([^"]*)"', txt)
                    if inst and aid and inst.group(1).lower() == folder.lower():
                        return dict(source="steam", url=f"steam://rungameid/{aid.group(1)}",
                                    title=name.group(1) if name else folder,
                                    cover=f"https://cdn.cloudflare.steamstatic.com/steam/apps/{aid.group(1)}/library_600x900.jpg",
                                    install_dir=str(lib / "common" / folder))
        low = os.path.normpath(path).lower()
        for g in epic_games():
            inst = (g.get("install_dir") or "").lower().rstrip("\\/")
            if inst and low.startswith(inst + os.sep):
                return dict(source="epic", url=g["url"], title=g["title"], install_dir=g["install_dir"])
    except Exception as ex:                                            # noqa: BLE001
        print("[identify_store]", ex)
    return None


def discord_apps() -> list[dict]:
    """Установленный Discord (обычный / PTB / Canary) как приложение в библиотеке."""
    la = os.environ.get("LOCALAPPDATA")
    out = []
    if not la:
        return out
    for folder, title in (("Discord", "Discord"), ("DiscordPTB", "Discord PTB"), ("DiscordCanary", "Discord Canary")):
        root = Path(la) / folder
        upd = root / "Update.exe"
        if not upd.is_file():
            continue
        exe_name = f"{folder}.exe"
        icon_exe = None
        for a in sorted(root.glob("app-*"), key=lambda x: x.name, reverse=True):
            if (a / exe_name).is_file():
                icon_exe = str(a / exe_name)
                break
        out.append(dict(id=f"app:{folder.lower()}", title=title, source="discord", found="discord",
                        exe=str(upd), args=f"--processStart {exe_name}", wd=str(root), url=None, score=1.0,
                        cover=None, installed=True, icon_exe=icon_exe or str(upd)))
    return out


SCAN_LOG: list[str] = []


def manual_game(path: str) -> dict:
    """Игра, которую пользователь добавил сам (.exe / .lnk / .url)."""
    p = Path(path)
    ext = p.suffix.lower()
    gid = "manual:%08x" % (zlib.crc32(str(p).lower().encode("utf-8")) & 0xFFFFFFFF)
    g = dict(id=gid, title=re.sub(r"[_]+", " ", p.stem).strip() or p.name, source="manual",
             found="manual", exe=None, args=None, wd=None, url=None, score=1.0, cover=None,
             installed=p.exists())
    if ext == ".exe":
        g.update(exe=str(p), wd=str(p.parent))
    elif ext == ".lnk":
        i = read_lnk(p)
        target = (i.get("target") or "").strip()
        if target and not os.path.isabs(target):
            target = str(p.parent / target)
        if not (target and os.path.isfile(target)):
            rel = i.get("rel")
            target = str(p.parent / rel) if rel and (p.parent / rel).is_file() else None
        g.update(exe=target, args=i.get("args"),
                 wd=i.get("wd") or (str(Path(target).parent) if target else None),
                 installed=bool(target))
    elif ext == ".url":
        u = read_url_file(p).get("url") or ""
        g.update(url=u or None, installed=bool(u))
        m = re.match(r"steam://(?:run|rungameid)/(\d+)", u)
        if m:
            g["cover"] = f"https://cdn.cloudflare.steamstatic.com/steam/apps/{m.group(1)}/library_600x900.jpg"
    else:
        g.update(exe=str(p), wd=str(p.parent))
    _apply_store_info(g)
    return g


def _apply_store_info(g: dict):
    """Если exe лежит в папке игры Steam/Epic — игра получает источник, название, обложку и запуск через магазин."""
    if g.get("exe") and not g.get("url"):
        info = identify_store(g["exe"])
        if info:
            g.update(source=info["source"], found=info["source"], url=info["url"], title=info["title"],
                     install_dir=info.get("install_dir"))
            if info.get("cover"):
                g["cover"] = info["cover"]


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9а-я]+", "", t.lower())


def _merge(games: list[dict]) -> list[dict]:
    """Убирает дубли (по exe/url) и ярлыки, которые лежат внутри папок магазинов."""
    seen, out = set(), []
    store_dirs = {str(Path(g["exe"]).parent).lower().rstrip("\\/") for g in games
                  if g.get("exe") and g["source"] in STORE_SOURCES}
    for g in games:
        key = (g.get("exe") or g.get("url") or g["id"]).lower()
        if key in seen:
            continue
        if g["source"] == "shortcut":
            t = (g.get("exe") or "").lower()
            if any(t.startswith(d + "\\") or t.startswith(d + "/") for d in store_dirs):
                continue
        seen.add(key)
        out.append(g)
    out.sort(key=lambda g: (-g["score"], g["title"].lower()))
    return out


def _enrich(desk: list[dict], stores: list[dict]) -> tuple[list[dict], list[dict]]:
    """Игры с рабочего стола получают обложку/источник/протокол из Steam, Epic и т.д.
    Возвращает (игры с рабочего стола после обогащения, магазинные игры, которым пары не нашлось)."""
    left = list(stores)
    res = []
    for d in desk:
        dexe = (d.get("exe") or "").lower()
        dt = _norm_title(d["title"])
        hit = None
        for s_ in left:
            sexe = (s_.get("exe") or "").lower()
            st = _norm_title(s_["title"])
            if (dexe and sexe and dexe == sexe) or (len(dt) >= 4 and len(st) >= 4 and (dt == st or dt in st or st in dt)):
                hit = s_
                break
        if hit:
            left.remove(hit)
            m = dict(hit)
            m["found"] = "desktop"
            m["exe"] = hit.get("exe") or d.get("exe")
            m["wd"] = hit.get("wd") or d.get("wd")
            res.append(m)
        else:
            res.append(d)
    return res, left


# ───────── кэш в %TEMP%: 1-й запуск сканирует, дальше — мгновенное чтение файла ─────────

def cache_path() -> Path:
    return Path(tempfile.gettempdir()) / "AuroraLauncher" / "games_cache.json"


def load_cache() -> list[dict]:
    try:
        d = json.loads(cache_path().read_text(encoding="utf-8"))
        if d.get("v") == 1 and isinstance(d.get("games"), list):
            return [g for g in d["games"] if isinstance(g, dict) and "id" in g and "title" in g]
    except (OSError, ValueError):
        pass
    return []


def save_cache(games: list[dict]):
    try:
        p = cache_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        clean = [{k: v for k, v in g.items() if not k.startswith("base_")} for g in games]
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"v": 1, "games": clean}, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)
    except OSError as ex:
        print("[cache] не удалось записать:", ex)


def games_sig(games: list[dict]) -> str:
    return json.dumps(sorted([g["id"], g.get("exe"), g.get("cover"), bool(g.get("installed")), g["source"]]
                             for g in games), ensure_ascii=False)


def scan_all(on_stage=None, on_partial=None) -> list[dict]:
    """Фазы: 1) рабочий стол (быстро, сразу показываем) → 2) магазины подтягивают обложки/источники
    → 3) меню «Пуск». Override-ы пользователя накладываются позже, в UI."""
    global _ROOTS_MEMO
    _ROOTS_MEMO = None
    SCAN_LOG.clear()
    say = on_stage or (lambda _t: None)
    part = on_partial or (lambda _g: None)
    manual = []
    for g in STORE.data["manual"]:                     # добавленные вручную — первыми: они главнее дублей
        g = dict(g)
        g["installed"] = bool(g.get("url")) or bool(g.get("exe") and os.path.exists(g["exe"]))
        _apply_store_info(g)                             # старые записи (добавленные раньше) тоже узнаём
        manual.append(g)

    say("Steam")                                        # 1) Steam без поиска .exe — список виден сразу
    steam = _safe(lambda: steam_games(True), SCAN_LOG)
    part(_merge(manual + steam))

    others: list[dict] = []                             # 2) остальные магазины
    for label, fn in (("Epic Games", epic_games), ("GOG", gog_games), ("Battle.net", bnet_games),
                      ("Discord", discord_apps)):
        if CANCEL.is_set():
            return []
        say(label)
        others += _safe(fn, SCAN_LOG)
    stores = steam + others
    part(_merge(manual + stores))

    say("рабочий стол")                                 # 3) рабочий стол + дочитываем .exe у Steam
    desk = _safe(lambda: scan_shortcuts(("desktop",)), SCAN_LOG)
    try:
        fill_exes(steam)
        desk, stores_left = _enrich(desk, stores)
    except Exception as ex:                                # noqa: BLE001
        SCAN_LOG.append(f"fill/enrich: {type(ex).__name__}: {ex}")
        stores_left = [g for g in stores if g not in steam] + steam
    part(_merge(manual + desk + stores_left))

    say("меню «Пуск»")
    menu = _safe(lambda: scan_shortcuts(("startmenu",)), SCAN_LOG)
    return _merge(manual + desk + stores_left + menu)


def diag_report() -> str:
    """Текст для диагностики: что лаунчер видит про Steam/Epic. Открывается по Ctrl+D."""
    L_ = [f"Aurora Launcher diagnostics  {time.strftime('%Y-%m-%d %H:%M:%S')}",
          f"python {sys.version.split()[0]}  frozen={getattr(sys, 'frozen', False)}  exe={sys.executable}",
          f"user={os.environ.get('USERNAME')}  admin={_is_admin()}", ""]
    try:
        L_.append("Steam: кандидаты путей (существующие):")
        for p in steam_root_candidates():
            L_.append(f"  {p}   libraryfolders.vdf: {(p / 'config' / 'libraryfolders.vdf').is_file()}")
        libs = steam_library_dirs()
        L_.append(f"Библиотеки Steam ({len(libs)}):")
        total = 0
        for lib in libs:
            n = len(list((lib / "steamapps").glob("appmanifest_*.acf")))
            total += n
            L_.append(f"  {lib}   игр (appmanifest): {n}")
        L_.append(f"Всего манифестов Steam: {total}")
    except Exception as ex:                                  # noqa: BLE001
        L_.append(f"  ! ошибка проверки Steam: {type(ex).__name__}: {ex}")
    try:
        eg = epic_games()
        L_.append(f"Epic: найдено игр {len(eg)}")
    except Exception as ex:                                  # noqa: BLE001
        L_.append(f"  ! ошибка проверки Epic: {type(ex).__name__}: {ex}")
    L_.append("")
    L_.append("Сообщения последнего скана:")
    L_ += [f"  {x}" for x in SCAN_LOG] or ["  (нет)"]
    return "\n".join(L_)


def _is_admin() -> bool:
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin()) if IS_WIN else False
    except Exception:                                        # noqa: BLE001
        return False


def finalize(games: list[dict]) -> list[dict]:
    """Скрытые убираем, выбранный пользователем источник накладываем."""
    res = []
    for g in games:
        if STORE.override(g["id"]).get("hidden"):
            continue
        res.append(apply_override(g))
    return res


# ───────────────────────────── запуск ─────────────────────────────

def launch(game: dict) -> str:
    """Игры магазинов (Steam/Epic/GOG/Battle.net) запускаются ЧЕРЕЗ магазин: многие (Fortnite и др.) отказываются
    стартовать напрямую по .exe («запустите по-другому»). Остальное — прямой запуск .exe."""
    exe = game.get("exe")
    proto = game.get("url")

    def open_uri(u: str):
        os.startfile(u) if IS_WIN else subprocess.Popen(["xdg-open", u])

    if proto and (game["source"] in STORE_SOURCES or not exe):
        open_uri(proto)
        return "через " + SOURCE_LABEL.get(game["source"], "магазин")
    if not exe or not os.path.isfile(exe):
        if proto:
            open_uri(proto)
            return "протокол (запасной путь)"
        raise FileNotFoundError(exe or "нет цели запуска")
    flags = 0x00000200 if IS_WIN else 0
    args = game.get("args")
    cmd = [exe] + (args.split(" ") if args else [])
    subprocess.Popen(cmd, cwd=game.get("wd") or os.path.dirname(exe), creationflags=flags)
    return ".exe"


def reveal(game: dict):
    exe = game.get("exe")
    if not exe or not os.path.exists(exe):
        raise FileNotFoundError("путь к игре неизвестен")
    if IS_WIN:
        subprocess.Popen(["explorer", "/select,", os.path.normpath(exe)])
    else:
        subprocess.Popen(["xdg-open", os.path.dirname(exe)])


# ───────────────────────────── векторный логотип ─────────────────────────────
# Контур логотипа (твой PNG, обведённый в кривые). Хранится прямо в коде, поэтому
# анимация «рисуется / стирается» работает без внешних файлов.

def _svg_to_path(d: str) -> QPainterPath:
    toks = re.findall(r"[MLCZ]|-?\d+(?:\.\d+)?", d)
    path, i, cmd = QPainterPath(), 0, ""
    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd == "Z":
                path.closeSubpath()
            continue
        if cmd == "M":
            path.moveTo(float(toks[i]), float(toks[i + 1]))
            i, cmd = i + 2, "L"
        elif cmd == "L":
            path.lineTo(float(toks[i]), float(toks[i + 1]))
            i += 2
        elif cmd == "C":
            v = [float(x) for x in toks[i:i + 6]]
            path.cubicTo(v[0], v[1], v[2], v[3], v[4], v[5])
            i += 6
        else:
            i += 1
    return path


_SHAPES: list[tuple[QPainterPath, float]] = []


def logo_shapes() -> list[tuple[QPainterPath, float]]:
    if not _SHAPES:
        for d in LOGO_PATHS:
            p = _svg_to_path(d)
            _SHAPES.append((p, p.length()))
    return _SHAPES


def _logo_grad(i: int) -> QLinearGradient:
    if i == 0:                                   # нижний «хвостик»
        g = QLinearGradient(12, 700, 382, 560)
        g.setColorAt(0.0, QColor("#5a00ff"))
        g.setColorAt(0.55, QColor("#a600f8"))
        g.setColorAt(1.0, QColor("#f200fa"))
    else:                                        # основная буква
        g = QLinearGradient(180, 0, 900, 760)
        g.setColorAt(0.0, QColor("#4d02fb"))
        g.setColorAt(0.35, QColor("#8d01f9"))
        g.setColorAt(0.72, QColor("#fb05b8"))
        g.setColorAt(1.0, QColor("#ff1f8e"))
    return g


def _clamp(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def _ease(x: float) -> float:                    # smoothstep
    x = _clamp(x)
    return x * x * (3 - 2 * x)


def _dashed_pen(brush, width: float, start: float, end: float, total: float) -> QPen:
    """Штрих, видимый только на отрезке [start, end] длины контура (длины в единицах логотипа)."""
    pen = QPen(brush, width)
    pen.setCapStyle(Qt.FlatCap)
    pen.setJoinStyle(Qt.RoundJoin)
    dash, gap = (end - start) / width, 2.0 * total / width
    pen.setDashPattern([dash, gap])
    pen.setDashOffset((-start / width) % (dash + gap))
    return pen


def paint_logo(p: QPainter, rect: QRectF, t: float | None = None, pen_px: float = 2.0):
    """t=None — статичный логотип. 0..1 — цикл: контур рисуется → заливка → заливка гаснет → контур стирается."""
    shapes = logo_shapes()
    s = min(rect.width() / LOGO_W, rect.height() / LOGO_H)
    w, h = LOGO_W * s, LOGO_H * s
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(rect.x() + (rect.width() - w) / 2, rect.y() + (rect.height() - h) / 2)
    p.scale(s, s)
    pw = pen_px / s
    for i, (path, total) in enumerate(shapes):
        grad = _logo_grad(i)
        if t is None:
            fill, a, b = 1.0, 0.0, total
        else:
            delay = 0.07 if i == 0 else 0.0
            drawn = _ease((t - delay) / 0.36)
            erased = _ease((t - 0.66 - delay) / 0.30)
            fill = _ease((t - 0.30 - delay) / 0.20) * (1.0 - _ease((t - 0.62 - delay) / 0.16))
            a, b = erased * total, drawn * total
        if fill > 0.004:
            p.setOpacity(fill)
            p.fillPath(path, QBrush(grad))
        if t is not None and b - a > 0.6:
            p.setOpacity(1.0 - 0.55 * fill)
            p.setBrush(Qt.NoBrush)
            gw = pw * 3.4                                   # мягкое свечение под линией
            p.setPen(_dashed_pen(QColor(170, 70, 255, 55), gw, a, b, total))
            p.drawPath(path)
            p.setPen(_dashed_pen(QBrush(grad), pw, a, b, total))
            p.drawPath(path)
        p.setOpacity(1.0)
    p.restore()


def logo_pixmap(size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    paint_logo(p, QRectF(size * 0.04, 0, size * 0.92, size), None)
    p.end()
    return pm


class LogoMark(QWidget):
    """Статичный логотип для шапки."""

    def __init__(self, w=38, parent=None):
        super().__init__(parent)
        self.setFixedSize(w, int(w * LOGO_H / LOGO_W) + 2)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def paintEvent(self, e):
        p = QPainter(self)
        paint_logo(p, QRectF(self.rect()), None)
        p.end()


class LogoLoader(QWidget):
    """Загрузка: логотип рисуется контуром, заливается и стирается — по кругу."""

    def __init__(self, width=240, period_ms=3900, parent=None):
        super().__init__(parent)
        self._w, self._period = width, period_ms
        self.setFixedSize(width, int(width * LOGO_H / LOGO_W) + 8)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self.update)

    def showEvent(self, e):
        self._clock.start()
        self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def paintEvent(self, e):
        t = (self._clock.elapsed() % self._period) / self._period if self._clock.isValid() else 0.0
        p = QPainter(self)
        inset = self._w * 0.02
        paint_logo(p, QRectF(self.rect()).adjusted(inset, 4, -inset, -4), t,
                   pen_px=max(1.5, self._w * 0.0125))
        p.end()


# ───────────────────────────── значки магазинов ─────────────────────────────

def _grad(c1: str, c2: str, x1=0.0, y1=0.0, x2=24.0, y2=24.0) -> QLinearGradient:
    g = QLinearGradient(x1, y1, x2, y2)
    g.setColorAt(0, QColor(c1))
    g.setColorAt(1, QColor(c2))
    return g


def draw_source_icon(p: QPainter, source: str, r: QRectF):
    """Аватарка магазина (векторная, рисуется в сетке 24×24)."""
    p.save()
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(r.topLeft())
    p.scale(r.width() / 24.0, r.height() / 24.0)
    white = QColor(255, 255, 255)
    p.setPen(Qt.NoPen)

    def line(x1, y1, x2, y2, w=2.0, col=white):
        pen = QPen(col, w)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))
        p.setPen(Qt.NoPen)

    def ring(cx, cy, rad, w=2.0, col=white):
        pen = QPen(col, w)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(cx, cy), rad, rad)
        p.setPen(Qt.NoPen)

    if source == "steam":
        p.setBrush(QBrush(_grad("#2f5d86", "#0d1620", 4, 0, 20, 24)))
        p.drawEllipse(QRectF(0.5, 0.5, 23, 23))
        ring(14.9, 9.4, 4.3, 1.9)
        p.setBrush(white)
        p.drawEllipse(QPointF(14.9, 9.4), 1.5, 1.5)
        line(6.4, 15.9, 11.7, 12.8, 2.3)
        line(3.6, 13.9, 6.5, 15.2, 1.8)
        ring(7.4, 16.2, 2.9, 1.9)
    elif source == "epic":
        p.setBrush(QBrush(_grad("#3b3b40", "#0c0c0e")))
        p.drawRoundedRect(QRectF(0.5, 0.5, 23, 23), 6.5, 6.5)
        shield = QPolygonF([QPointF(5.6, 4.6), QPointF(18.4, 4.6), QPointF(18.4, 15.6),
                            QPointF(12, 20.2), QPointF(5.6, 15.6)])
        p.setBrush(white)
        p.drawPolygon(shield)
        dark = QColor("#16161a")
        p.setBrush(dark)
        p.drawRect(QRectF(8.7, 7.6, 1.9, 8.0))
        p.drawRect(QRectF(8.7, 7.6, 6.5, 1.8))
        p.drawRect(QRectF(8.7, 10.7, 5.2, 1.7))
        p.drawRect(QRectF(8.7, 13.8, 6.5, 1.8))
    elif source == "gog":
        p.setBrush(QBrush(_grad("#b05ad8", "#5a2386")))
        p.drawRoundedRect(QRectF(0.5, 0.5, 23, 23), 6.5, 6.5)
        f = QFont("Segoe UI", 1)
        f.setPixelSize(8)
        f.setWeight(QFont.Black)
        p.setFont(f)
        p.setPen(white)
        p.drawText(QRectF(0, 0, 24, 24), Qt.AlignCenter, "GOG")
    elif source == "battlenet":
        p.setBrush(QBrush(_grad("#2fb0ff", "#0646c8")))
        p.drawEllipse(QRectF(0.5, 0.5, 23, 23))
        p.setBrush(white)
        for pts in (((12, 3.6), (15.2, 8.2), (12, 11.2), (8.8, 8.2)),
                    ((20.4, 12), (16, 15.2), (12.9, 12), (16, 8.8)),
                    ((12, 20.4), (8.8, 15.8), (12, 12.8), (15.2, 15.8)),
                    ((3.6, 12), (8, 8.8), (11.1, 12), (8, 15.2))):
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
    elif source == "discord":
        p.setBrush(QBrush(_grad("#7a86ff", "#4752c4")))
        p.drawEllipse(QRectF(0.5, 0.5, 23, 23))
        p.setBrush(white)
        face = QPainterPath()
        face.addRoundedRect(QRectF(4.6, 7.2, 14.8, 10.2), 5.2, 5.2)
        p.drawPath(face)
        p.setBrush(QColor("#4752c4"))
        p.drawEllipse(QPointF(9.4, 12.4), 1.7, 2.1)
        p.drawEllipse(QPointF(14.6, 12.4), 1.7, 2.1)
        p.setBrush(white)
        p.drawPolygon(QPolygonF([QPointF(6.2, 8.4), QPointF(8.6, 5.8), QPointF(9.6, 8.6)]))
        p.drawPolygon(QPolygonF([QPointF(17.8, 8.4), QPointF(15.4, 5.8), QPointF(14.4, 8.6)]))
    elif source == "torrent":
        p.setBrush(QBrush(_grad("#62dc78", "#168a3c")))
        p.drawEllipse(QRectF(0.5, 0.5, 23, 23))
        line(12, 5.8, 12, 14.6, 2.5)
        p.setPen(QPen(white, 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([QPointF(7.8, 10.8), QPointF(12, 15.2), QPointF(16.2, 10.8)]))
        p.setPen(Qt.NoPen)
        line(7.2, 18.6, 16.8, 18.6, 2.3)
    elif source == "shortcut":
        p.setBrush(QBrush(_grad("#7f8cff", "#4a35d8")))
        p.drawRoundedRect(QRectF(0.5, 0.5, 23, 23), 6.5, 6.5)
        line(8, 16, 15.6, 8.4, 2.3)
        p.setPen(QPen(white, 2.3, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPolyline(QPolygonF([QPointF(9.4, 7.8), QPointF(16.2, 7.8), QPointF(16.2, 14.6)]))
        p.setPen(Qt.NoPen)
    elif source == "web":
        p.setBrush(QBrush(_grad("#2fd0d8", "#1760c4")))
        p.drawEllipse(QRectF(0.5, 0.5, 23, 23))
        ring(12, 12, 6.6, 1.5)
        p.setPen(QPen(white, 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(12, 12), 2.9, 6.6)
        p.drawLine(QPointF(5.4, 12), QPointF(18.6, 12))
        p.setPen(Qt.NoPen)
    else:                                          # manual / «Другое» — геймпад
        p.setBrush(QBrush(_grad("#9aa3b8", "#4b5366")))
        p.drawRoundedRect(QRectF(0.5, 0.5, 23, 23), 6.5, 6.5)
        p.setBrush(white)
        p.drawRoundedRect(QRectF(4.2, 7.8, 15.6, 8.8), 4.4, 4.4)
        dk = QColor("#4b5366")
        p.setBrush(dk)
        p.drawRect(QRectF(7.0, 10.9, 4.4, 1.5))
        p.drawRect(QRectF(8.45, 9.45, 1.5, 4.4))
        p.drawEllipse(QPointF(15.0, 11.2), 1.0, 1.0)
        p.drawEllipse(QPointF(17.0, 13.2), 1.0, 1.0)
    p.restore()


BRAND_FILES = {"steam": "steam.png", "epic": "epic.png", "torrent": "torrent.png", "web": "web.png"}
_BRAND: dict[str, QPixmap | None] = {}


def _brand(source: str) -> QPixmap | None:
    """Настоящие логотипы из assets/icons (без белого фона); нет файла — рисуем запасную векторную."""
    if source not in _BRAND:
        f = ROOT / "assets" / "icons" / BRAND_FILES.get(source, "")
        pm = QPixmap(str(f)) if source in BRAND_FILES and f.is_file() else None
        _BRAND[source] = pm if pm is not None and not pm.isNull() else None
    return _BRAND[source]


_ICON_CACHE: dict[tuple[str, int], QPixmap] = {}


def source_pixmap(source: str, size: int) -> QPixmap:
    key = (source, size)
    if key not in _ICON_CACHE:
        dpr = 2
        pm = QPixmap(size * dpr, size * dpr)
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        br = _brand(source)
        if br:
            p.setRenderHint(QPainter.Antialiasing, True)
            p.setRenderHint(QPainter.SmoothPixmapTransform, True)
            sc = br.scaled(size * dpr, size * dpr, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            sc.setDevicePixelRatio(dpr)
            w, h = sc.width() / dpr, sc.height() / dpr
            x, y = (size - w) / 2, (size - h) / 2
            if source == "steam":                                   # квадратная иконка Steam — скругляем
                path = QPainterPath()
                path.addRoundedRect(QRectF(x, y, w, h), size * 0.24, size * 0.24)
                p.setClipPath(path)
            p.drawPixmap(QPointF(x, y), sc)
        else:
            draw_source_icon(p, source, QRectF(0, 0, size, size))
        p.end()
        _ICON_CACHE[key] = pm
    return _ICON_CACHE[key]


def gear_pixmap(size: int, color=QColor(255, 255, 255, 215)) -> QPixmap:
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.translate(size / 2, size / 2)
    k = size / 24.0
    p.scale(k, k)
    p.setPen(Qt.NoPen)
    p.setBrush(color)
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


# ───────────────────────────── UI: стекло ─────────────────────────────
# Правило: при наведении НИЧЕГО не белеет — только мягкий фиолетовый акцент на рамке.

QSS = """
#root { background: transparent; }
#glass {
    background: rgba(255,255,255,0.055);
    border: 1px solid rgba(255,255,255,0.16);
    border-radius: 26px;
}
#title { color: rgba(255,255,255,0.95); font-size: 14px; font-weight: 600; }
#sub { color: rgba(255,255,255,0.46); font-size: 11px; }
#warn { color: rgba(255,200,110,0.95); font-size: 11px; }
#brand { color: rgba(255,255,255,0.78); font-size: 13px; font-weight: 800; letter-spacing: 3px; }
#h1 { color: rgba(255,255,255,0.92); font-size: 17px; font-weight: 700; }
#search { background: rgba(0,0,0,0.28); border: 1px solid rgba(255,255,255,0.14);
          border-radius: 18px; padding: 9px 14px; color: white; font-size: 13px; }
#search:focus { border: 1px solid rgba(160,146,255,0.60); border-radius: 18px; }
#chip { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.13);
        border-radius: 16px; padding: 6px 13px 6px 9px; color: rgba(255,255,255,0.64); font-size: 12px; }
#chip:hover { background: rgba(139,124,255,0.16); border: 1px solid rgba(160,146,255,0.45);
              border-radius: 16px; color: white; }
#chip:checked { background: rgba(139,124,255,0.30); border: 1px solid rgba(176,164,255,0.65);
                border-radius: 16px; color: white; }
#play { background: rgba(255,255,255,0.12); border: 1px solid rgba(255,255,255,0.24);
        border-radius: 16px; padding: 8px 0; color: white; font-size: 12.5px; font-weight: 600; }
#play:hover { background: rgba(139,124,255,0.42); border: 1px solid rgba(176,164,255,0.80);
              border-radius: 16px; }
#add { background: rgba(139,124,255,0.24); border: 1px solid rgba(176,164,255,0.50);
       border-radius: 17px; padding: 7px 16px; color: white; font-size: 12.5px; font-weight: 600; }
#add:hover { background: rgba(139,124,255,0.46); border: 1px solid rgba(196,186,255,0.85);
             border-radius: 17px; }
#xbtn { background: rgba(255,255,255,0.07); border: 1px solid rgba(255,255,255,0.16);
        border-radius: 14px; color: rgba(255,255,255,0.7); }
#xbtn:hover { background: rgba(139,124,255,0.30); border: 1px solid rgba(176,164,255,0.60);
              border-radius: 14px; color: white; }
#dlg { background: rgba(19,21,35,0.98); border: 1px solid rgba(255,255,255,0.18); border-radius: 22px; }
#ghost { background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.16); border-radius: 17px;
         padding: 7px 16px; color: white; font-size: 12.5px; }
#ghost:hover { background: rgba(139,124,255,0.26); border: 1px solid rgba(176,164,255,0.60); border-radius: 17px; }
#gear { background: rgba(0,0,0,0.34); border: 1px solid rgba(255,255,255,0.18); border-radius: 15px; }
#gear:hover { background: rgba(139,124,255,0.42); border: 1px solid rgba(190,180,255,0.85);
              border-radius: 15px; }
QScrollBar:vertical { background: transparent; width: 9px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,0.22); border-radius: 4px; min-height: 40px; }
QScrollBar::handle:vertical:hover { background: rgba(160,146,255,0.55); }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; }
"""

MENU_QSS = """
QMenu { background: rgba(19,21,35,0.97); border: 1px solid rgba(255,255,255,0.16);
        border-radius: 14px; padding: 6px; }
QMenu::item { padding: 7px 18px 7px 8px; border-radius: 9px; color: rgba(255,255,255,0.90);
              font-size: 12.5px; }
QMenu::item:selected { background: rgba(139,124,255,0.30); }
QMenu::item:disabled { color: rgba(255,255,255,0.42); font-size: 11px; }
QMenu::separator { height: 1px; background: rgba(255,255,255,0.10); margin: 5px 8px; }
QMenu::icon { padding-left: 6px; }
"""

CARD_W, CARD_H, GAP = 186, 258, 14
COVER_CACHE: dict[str, QPixmap] = {}
COVER_DIR = Path(tempfile.gettempdir()) / "AuroraLauncher" / "covers"


def cover_file(url: str) -> Path:
    return COVER_DIR / ("%08x.jpg" % (zlib.crc32(url.encode("utf-8")) & 0xFFFFFFFF))


def make_cover(pm: QPixmap) -> QPixmap:
    """Обложка сразу в размер карточки ×2 (для чёткости): дальше она рисуется без масштабирования."""
    W, H = CARD_W * 2, CARD_H * 2
    sc = pm.scaled(W, H, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
    c = sc.copy((sc.width() - W) // 2, (sc.height() - H) // 2, W, H)
    c.setDevicePixelRatio(2)
    return c


def glass_menu(parent: QWidget) -> QMenu:
    m = QMenu(parent)
    m.setWindowFlags(m.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
    m.setAttribute(Qt.WA_TranslucentBackground)
    m.setStyleSheet(MENU_QSS)
    return m


_EXE_ICONS: dict[str, QPixmap | None] = {}
_ICON_PROV: QFileIconProvider | None = None


def exe_icon(path: str) -> QPixmap | None:
    """Значок из самого .exe (то, что видно в проводнике)."""
    global _ICON_PROV
    if path in _EXE_ICONS:
        return _EXE_ICONS[path]
    pm = None
    try:
        if os.path.isfile(path):
            _ICON_PROV = _ICON_PROV or QFileIconProvider()
            ic = _ICON_PROV.icon(QFileInfo(path))
            q = ic.pixmap(QSize(64, 64))
            if not q.isNull():
                pm = q
    except Exception:                               # noqa: BLE001
        pm = None
    _EXE_ICONS[path] = pm
    return pm


class Card(QWidget):
    """Стеклянная карточка: обложка, значок магазина (без подписи), ⚙, название и «Играть»."""
    playRequested = Signal(dict)
    settingsRequested = Signal(dict, QPoint)

    def __init__(self, game: dict, net: QNetworkAccessManager, parent=None):
        super().__init__(parent)
        self.g = game
        self.setObjectName("card")
        self.setFixedSize(CARD_W, CARD_H)
        self.setCursor(Qt.PointingHandCursor)
        self._pix: QPixmap | None = None
        self._hover = 0.0
        self._anim = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(2)

        row = QHBoxLayout()
        badge = QLabel()
        badge.setFixedSize(30, 30)
        badge.setPixmap(source_pixmap(game["source"], 30))
        badge.setToolTip(SOURCE_LABEL.get(game["source"], game["source"]))
        row.addWidget(badge)
        row.addStretch(1)
        self.gear = QPushButton()
        self.gear.setObjectName("gear")
        self.gear.setFixedSize(30, 30)
        self.gear.setIcon(QIcon(gear_pixmap(16)))
        self.gear.setIconSize(QSize(16, 16))
        self.gear.setCursor(Qt.PointingHandCursor)
        self.gear.setToolTip("Настройки игры: источник, папка, убрать")
        self.gear.clicked.connect(
            lambda: self.settingsRequested.emit(self.g, self.gear.mapToGlobal(QPoint(0, self.gear.height() + 6))))
        row.addWidget(self.gear)
        lay.addLayout(row)
        lay.addStretch(1)

        t = QLabel(game["title"])
        t.setObjectName("title")
        t.setWordWrap(True)
        t.setMaximumHeight(44)
        t.setToolTip(game["title"])
        lay.addWidget(t)
        if not game["installed"]:
            s = QLabel("не найдена на диске")
            s.setObjectName("warn")
        else:
            s = QLabel(FOUND_RU.get(game.get("found", ""), game.get("found", "")))
            s.setObjectName("sub")
        lay.addWidget(s)
        lay.addSpacing(6)

        b = QPushButton("▶  Играть")
        b.setObjectName("play")
        b.setCursor(Qt.PointingHandCursor)
        b.clicked.connect(lambda: self.playRequested.emit(self.g))
        lay.addWidget(b)

        self._icon: QPixmap | None = None
        self.sig = None
        self.cover_started = False
        self.queued = False

    def start_cover(self, net: QNetworkAccessManager):
        """Загрузка обложки: память → файл в %TEMP% → сеть. Вызывается очередью окна, сверху вниз."""
        if self.cover_started:
            return
        self.cover_started = True
        url = self.g.get("cover")
        if not url:
            if self.g.get("icon_exe") or self.g.get("exe"):
                self._icon = exe_icon(self.g.get("icon_exe") or self.g["exe"])
                self.update()
            return
        if url in COVER_CACHE:
            self._set_art(COVER_CACHE[url])
            return
        f = cover_file(url)
        if f.is_file():
            pm = QPixmap(str(f))
            if not pm.isNull():
                pm.setDevicePixelRatio(2)
                COVER_CACHE[url] = pm
                self._set_art(pm)
                return
        reply = net.get(QNetworkRequest(QUrl(url)))
        reply.finished.connect(lambda r=reply, u=url: self._got_art(r, u))

    def _got_art(self, reply, url):
        data = reply.readAll().data()
        reply.deleteLater()
        pm = QPixmap()
        if not data or not pm.loadFromData(data) or pm.isNull():
            return
        c = make_cover(pm)
        COVER_CACHE[url] = c
        try:
            COVER_DIR.mkdir(parents=True, exist_ok=True)
            c.save(str(cover_file(url)), "JPG", 88)
        except OSError:
            pass
        try:
            self._set_art(c)
        except RuntimeError:                       # карточку уже убрали
            pass

    def _set_art(self, pm: QPixmap):
        self._pix = pm
        self.update()

    # hover: только лёгкий зум обложки и фиолетовая рамка — никакого «побеления»
    def enterEvent(self, e):
        self._tween(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._tween(0.0)
        super().leaveEvent(e)

    def _tween(self, end):
        a = QPropertyAnimation(self, b"hover", self)
        a.setDuration(220 if end else 280)
        a.setStartValue(self._hover)
        a.setEndValue(end)
        a.start()
        self._anim = a

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(r, 22, 22)
        p.setClipPath(path)

        h = zlib.crc32(self.g["id"].encode("utf-8")) % 360       # стабильный цвет (hash() меняется при запуске)
        if self._pix:
            k = 1.0 + 0.045 * self._hover            # зум трансформацией painter-а, без пересчёта пикселей
            if k > 1.0005:
                p.save()
                p.translate(CARD_W / 2, CARD_H / 2)
                p.scale(k, k)
                p.translate(-CARD_W / 2, -CARD_H / 2)
                p.drawPixmap(0, 0, self._pix)
                p.restore()
            else:
                p.drawPixmap(0, 0, self._pix)
        else:
            lg = QLinearGradient(0, 0, CARD_W * 0.6, CARD_H)
            lg.setColorAt(0, QColor.fromHsl(h, 150, 92))
            lg.setColorAt(1, QColor.fromHsl((h + 55) % 360, 140, 30))
            p.fillRect(r, lg)
        if self._icon and not self._pix:                          # нет обложки — значок самой игры
            iw = self._icon.deviceIndependentSize().width()
            p.drawPixmap(QPointF((CARD_W - iw) / 2, 78 - 12 * self._hover), self._icon)
        shade = QLinearGradient(0, 70, 0, CARD_H)                 # затемнение под текст
        shade.setColorAt(0, QColor(6, 7, 12, 0))
        shade.setColorAt(0.55, QColor(6, 7, 12, 170 + int(30 * self._hover)))
        shade.setColorAt(1, QColor(6, 7, 12, 235))
        p.fillRect(r, shade)
        top = QLinearGradient(0, 0, 0, 60)                        # затемнение под значок и ⚙
        top.setColorAt(0, QColor(0, 0, 0, 90))
        top.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(r, top)

        p.setClipping(False)                                      # рамка: белая → фиолетовая
        k = self._hover
        col = QColor(int(255 - 105 * k), int(255 - 120 * k), 255, int(46 + 170 * k))
        p.setPen(QPen(col, 1.3))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(r, 22, 22)
        p.end()

    def _get_hover(self):
        return self._hover

    def _set_hover(self, v):
        self._hover = float(v)
        self.update()

    hover = Property(float, _get_hover, _set_hover)


class ScanWorker(QObject):
    """Скан в daemon-потоке: не держит процесс при закрытии окна и не морозит анимацию."""
    stage = Signal(str)
    partial = Signal(list)
    done = Signal(list, list)
    failed = Signal(str)

    def start(self):
        threading.Thread(target=self._run, daemon=True, name="aurora-scan").start()

    def _run(self):
        try:
            games = scan_all(self.stage.emit, self.partial.emit)
            if CANCEL.is_set():
                return
            save_cache(games)
            self.done.emit(games, list(SCAN_LOG))
        except Exception as ex:                    # noqa: BLE001
            if not CANCEL.is_set():
                self.failed.emit(f"{type(ex).__name__}: {ex}")


class AskText(QDialog):
    """Маленький тёмный диалог ввода текста (вместо серого системного)."""

    def __init__(self, parent, title: str, text: str):
        super().__init__(parent, Qt.FramelessWindowHint | Qt.Dialog)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        box = QFrame()
        box.setObjectName("dlg")
        outer.addWidget(box)
        lay = QVBoxLayout(box)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(12)
        h = QLabel(title)
        h.setObjectName("h1")
        lay.addWidget(h)
        self.edit = QLineEdit(text)
        self.edit.setObjectName("search")
        self.edit.setMinimumWidth(380)
        self.edit.selectAll()
        self.edit.returnPressed.connect(self.accept)
        lay.addWidget(self.edit)
        row = QHBoxLayout()
        row.addStretch(1)
        no = QPushButton("Отмена")
        no.setObjectName("ghost")
        ok = QPushButton("Сохранить")
        ok.setObjectName("add")
        for b in (no, ok):
            b.setCursor(Qt.PointingHandCursor)
            row.addWidget(b)
        no.clicked.connect(self.reject)
        ok.clicked.connect(self.accept)
        lay.addLayout(row)

    @staticmethod
    def ask(parent, title: str, text: str) -> str | None:
        d = AskText(parent, title, text)
        d.adjustSize()
        d.move(parent.geometry().center() - d.rect().center())
        d.edit.setFocus()
        return d.edit.text() if d.exec() == QDialog.Accepted else None


FILTERS = [("all", "Все"), ("steam", "Steam"), ("epic", "Epic Games"), ("gog", "GOG"),
           ("battlenet", "Battle.net"), ("discord", "Discord"), ("torrent", "Торрент"), ("shortcut", "Ярлыки"),
           ("web", "Веб"), ("manual", "Другое")]
PAGE_GRID, PAGE_LOADER, PAGE_EMPTY = 0, 1, 2


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Aurora Launcher")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAcceptDrops(True)
        self.resize(1240, 800)
        self._drag = None
        self._scanning = False
        self._first_scan = True
        self._cols = 0
        self._status_base = ""
        self.games: list[dict] = []
        self.cards: list[Card] = []
        self.card_cache: dict[str, Card] = {}
        self._cover_q: deque = deque()
        self._cover_timer = QTimer(self)
        self._cover_timer.setInterval(1)
        self._cover_timer.timeout.connect(self._pump_covers)
        self._wall_src: QPixmap | None = None
        self._wall: QPixmap | None = None
        self.overlay = None
        self.flt = "all"
        self.net = QNetworkAccessManager(self)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        glass = QFrame()
        glass.setObjectName("glass")
        outer.addWidget(glass)
        root = QVBoxLayout(glass)
        root.setContentsMargins(20, 16, 20, 20)
        root.setSpacing(14)

        # ── шапка
        top = QHBoxLayout()
        top.setSpacing(10)
        top.addWidget(LogoMark(40))
        brand = QLabel("AURORA")
        brand.setObjectName("brand")
        top.addWidget(brand)
        top.addSpacing(10)
        self.search = QLineEdit()
        self.search.setObjectName("search")
        self.search.setPlaceholderText("  Поиск по библиотеке…   (Ctrl+F)")
        self._st = QTimer(self)
        self._st.setSingleShot(True)
        self._st.setInterval(140)
        self._st.timeout.connect(self.apply)
        self.search.textChanged.connect(lambda _t: self._st.start())
        self.search.setFixedWidth(380)
        top.addWidget(self.search)
        top.addStretch(1)
        self.mini = LogoLoader(46, 3200)
        self.mini.hide()
        top.addWidget(self.mini)
        self.status = QLabel("")
        self.status.setObjectName("sub")
        top.addWidget(self.status)
        top.addSpacing(6)
        self.btn_add = QPushButton("＋  Добавить игру")
        self.btn_add.setObjectName("add")
        self.btn_add.setCursor(Qt.PointingHandCursor)
        self.btn_add.clicked.connect(self.add_game)
        top.addWidget(self.btn_add)
        self.btn_ov = QPushButton("Оверлей")
        self.btn_ov.setObjectName("xbtn")
        self.btn_ov.setFixedSize(84, 30)
        self.btn_ov.setCursor(Qt.PointingHandCursor)
        self.btn_ov.setToolTip("Панель поверх игры: плеер, таймер, напоминания, заметки")
        self.btn_ov.clicked.connect(lambda: self.overlay.open_preview() if self.overlay else None)
        self.btn_ov.setVisible(OVERLAY_OK)
        top.addWidget(self.btn_ov)
        self.btn_lang = QPushButton(i18n.LANG.upper())
        self.btn_lang.setObjectName("xbtn")
        self.btn_lang.setFixedSize(40, 30)
        self.btn_lang.setCursor(Qt.PointingHandCursor)
        self.btn_lang.setToolTip("Язык / Language")
        self.btn_lang.clicked.connect(lambda: self.set_language("en" if i18n.LANG == "ru" else "ru"))
        top.addWidget(self.btn_lang)
        for label, fn, tip in (("↺", self.rescan, "Пересканировать (F5)"),
                               ("—", self.showMinimized, "Свернуть"), ("✕", self.close, "Закрыть")):
            b = QPushButton(label)
            b.setObjectName("xbtn")
            b.setToolTip(tip)
            b.setFixedSize(34, 30)
            b.setCursor(Qt.PointingHandCursor)
            b.clicked.connect(fn)
            top.addWidget(b)
        root.addLayout(top)

        # ── фильтры (значки магазинов вместо слов)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.filters: dict[str, QPushButton] = {}
        for key, label in FILTERS:
            b = QPushButton(label)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setChecked(key == "all")
            b.setCursor(Qt.PointingHandCursor)
            b.setFixedHeight(32)                      # = 2 × border-radius, иначе у чипа без значка «квадратные» углы
            b.setVisible(key == "all")
            if key != "all":
                b.setIcon(QIcon(source_pixmap(key, 18)))
                b.setIconSize(QSize(18, 18))
            b.clicked.connect(lambda _=False, x=key: self.set_filter(x))
            chips.addWidget(b)
            self.filters[key] = b
        chips.addStretch(1)
        root.addLayout(chips)

        # ── страницы: сетка / загрузка / пусто
        self.stack = QStackedLayout()
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setStyleSheet("QScrollArea{background:transparent;border:none}")
        self.scroll.viewport().setAutoFillBackground(False)
        self.grid_host = QWidget()
        self.grid_host.setObjectName("root")
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(4, 4, 4, 4)
        self.grid.setSpacing(GAP)
        self.scroll.setWidget(self.grid_host)
        self.stack.addWidget(self.scroll)

        loader_page = QWidget()
        lv = QVBoxLayout(loader_page)
        lv.addStretch(1)
        self.big = LogoLoader(300, 4200)
        lv.addWidget(self.big, 0, Qt.AlignHCenter)
        self.stage_lbl = QLabel("Ищу игры…")
        self.stage_lbl.setObjectName("h1")
        self.stage_lbl.setAlignment(Qt.AlignCenter)
        lv.addSpacing(10)
        lv.addWidget(self.stage_lbl)
        hint = QLabel("Steam · Epic Games · GOG · Battle.net · ярлыки")
        hint.setObjectName("sub")
        hint.setAlignment(Qt.AlignCenter)
        lv.addWidget(hint)
        lv.addStretch(2)
        self.stack.addWidget(loader_page)

        empty_page = QWidget()
        ev = QVBoxLayout(empty_page)
        ev.addStretch(1)
        self.empty_lbl = QLabel("")
        self.empty_lbl.setObjectName("h1")
        self.empty_lbl.setAlignment(Qt.AlignCenter)
        self.empty_lbl.setWordWrap(True)
        ev.addWidget(self.empty_lbl)
        self.empty_sub = QLabel("")
        self.empty_sub.setObjectName("sub")
        self.empty_sub.setAlignment(Qt.AlignCenter)
        self.empty_sub.setWordWrap(True)
        ev.addWidget(self.empty_sub)
        ev.addSpacing(12)
        self.empty_btn = QPushButton("＋  Добавить игру")
        self.empty_btn.setObjectName("add")
        self.empty_btn.setCursor(Qt.PointingHandCursor)
        self.empty_btn.clicked.connect(self.add_game)
        ev.addWidget(self.empty_btn, 0, Qt.AlignHCenter)
        self.diag_btn = QPushButton("Диагностика")
        self.diag_btn.setObjectName("ghost")
        self.diag_btn.setCursor(Qt.PointingHandCursor)
        self.diag_btn.clicked.connect(self.show_diag)
        ev.addSpacing(6)
        ev.addWidget(self.diag_btn, 0, Qt.AlignHCenter)
        ev.addStretch(2)
        self.stack.addWidget(empty_page)
        root.addLayout(self.stack, 1)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: (self.search.setFocus(), self.search.selectAll()))
        QShortcut(QKeySequence("F5"), self, activated=self.rescan)
        QShortcut(QKeySequence("Ctrl+D"), self, activated=self.show_diag)

        self.stack.setCurrentIndex(PAGE_LOADER)
        self._sig = ""
        cached = load_cache()                      # мгновенный старт из %TEMP%
        if cached:
            self._sig = games_sig(cached)
            self._first_scan = False
            self.games = finalize(cached)
            QTimer.singleShot(0, self.apply)
        QTimer.singleShot(150, self.rescan)        # …а свежий скан идёт фоном
        QTimer.singleShot(600, self._init_overlay)

    # ── фон: wallpaper внутри окна — именно его «режет» стекло
    def paintEvent(self, e):
        p = QPainter(self)
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()).adjusted(14, 14, -14, -14), 26, 26)
        p.setClipPath(path)
        if WALLPAPER.exists():
            if self._wall_src is None:
                self._wall_src = QPixmap(str(WALLPAPER))
            if self._wall is None or self._wall.size() != self.size():
                mode = Qt.FastTransformation if getattr(self, "_rt", None) and self._rt.isActive() \
                    else Qt.SmoothTransformation
                big = self._wall_src.scaled(self.size(), Qt.KeepAspectRatioByExpanding, mode)
                self._wall = big.copy((big.width() - self.width()) // 2, (big.height() - self.height()) // 2,
                                      self.width(), self.height())
            p.drawPixmap(0, 0, self._wall)
            p.fillRect(self.rect(), QColor(5, 6, 10, 110))
        else:
            p.fillRect(self.rect(), QColor(8, 9, 16, 238))
        p.end()
        super().paintEvent(e)

    # ── статус
    def set_status(self, text: str):
        self._status_base = text
        self.status.setText(text)

    def flash(self, text: str, ms: int = 4200):
        self.status.setText(text)
        QTimer.singleShot(ms, lambda: self.status.setText(self._status_base))

    # ── скан
    def rescan(self):
        if self._scanning:
            return
        self._scanning = True
        self._scan_t0 = time.monotonic()
        self.mini.show()
        self.set_status("обновляю список…" if self.games else "сканирую…")
        if not self.games:
            self.stage_lbl.setText("Ищу игры…")
            self.stack.setCurrentIndex(PAGE_LOADER)
        self.worker = ScanWorker(self)
        self.worker.stage.connect(lambda t: self.stage_lbl.setText(f"Ищу игры: {t}"))
        self.worker.partial.connect(self._scan_partial)
        self.worker.done.connect(self._scan_done)
        self.worker.failed.connect(self._scan_failed)
        self.worker.start()

    def _scan_partial(self, games):
        # промежуточный результат (рабочий стол) показываем только если кэша не было
        if self.games or not games or not self._scanning:
            return
        self.games = finalize(games)
        self.apply()

    def _scan_done(self, games, log):
        wait = max(0.0, 1.6 - (time.monotonic() - self._scan_t0)) if self._first_scan and not self.games else 0.0
        self._first_scan = False
        QTimer.singleShot(int(wait * 1000), lambda: self._scan_finish(games, log))

    def _scan_finish(self, games, log):
        for e in log:
            print("[scan]", e)
        self._scanning = False
        self.mini.hide()
        sig = games_sig(games)
        if sig != self._sig or not self.games:
            old_ids = {g["id"] for g in self.games}
            self._sig = sig
            self.games = finalize(games)
            self.apply()
            new = [g for g in self.games if g["id"] not in old_ids]
            if old_ids and new:
                self.flash(f"найдено новых игр: {len(new)}")
        else:
            self.apply()

    def _scan_failed(self, msg):
        self._scanning = False
        self.mini.hide()
        print("[scan] FAILED:", msg)
        self.apply()
        self.flash(f"ошибка скана: {msg}. Ctrl+D — диагностика", 12000)

    def show_diag(self):
        f = Path(tempfile.gettempdir()) / "AuroraLauncher" / "diag.txt"
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(diag_report(), encoding="utf-8")
            if IS_WIN:
                subprocess.Popen(["notepad.exe", str(f)])
            else:
                subprocess.Popen(["xdg-open", str(f)])
        except Exception as ex:                    # noqa: BLE001
            self.flash(f"диагностика не открылась: {ex}")

    def _init_overlay(self):
        if not OVERLAY_OK or self.overlay is not None:
            return
        try:
            self.overlay = OverlayController(STORE, self._raise_self, logo_pixmap(96))
            self.overlay.lang_changed.connect(lambda _l: self._after_language())
            hk = self.overlay.hotkey
            self.btn_ov.setToolTip(f"Панель поверх игры (в игре: {hk})")
            self._init_tray()
        except Exception as ex:                    # noqa: BLE001
            print("[overlay] не запустился:", ex)
            self.btn_ov.hide()

    def _init_tray(self):
        from PySide6.QtWidgets import QSystemTrayIcon
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(QIcon(logo_pixmap(64)), self)
        self.tray.setToolTip("Aurora Launcher")
        m = glass_menu(self)
        m.addAction("Открыть лаунчер").triggered.connect(self._raise_self)
        m.addAction("Диагностика").triggered.connect(self.show_diag)
        if self.overlay is not None:
            m.addAction("Оверлей").triggered.connect(self.overlay.open_preview)
        m.addSeparator()
        m.addAction("Выход").triggered.connect(self.close)
        self.tray.setContextMenu(m)
        self.tray.activated.connect(lambda r: self._raise_self() if r == QSystemTrayIcon.Trigger else None)
        self.tray.show()

    def set_language(self, lang: str):
        i18n.apply_language(lang, STORE)
        self._after_language()

    def _after_language(self):
        self.btn_lang.setText(i18n.LANG.upper())
        self.apply()
        if self.overlay:
            self.overlay.refresh_language()

    def _raise_self(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    # ── фильтры / сетка
    def _queue_covers(self):
        for c in self.cards:                          # порядок = порядок на экране: верхние карточки грузятся первыми
            if not c.cover_started and not c.queued:
                c.queued = True
                self._cover_q.append(c)
        if self._cover_q and not self._cover_timer.isActive():
            self._cover_timer.start()

    def _pump_covers(self):
        for _ in range(3):
            if not self._cover_q:
                self._cover_timer.stop()
                return
            c = self._cover_q.popleft()
            try:
                c.start_cover(self.net)
            except RuntimeError:
                pass

    def set_filter(self, f):
        self.flt = f
        self.apply()

    def apply(self, *_):
        counts: dict[str, int] = {}
        for g in self.games:
            counts[g["source"]] = counts.get(g["source"], 0) + 1
        for key, label in FILTERS:
            b = self.filters[key]
            n = len(self.games) if key == "all" else counts.get(key, 0)
            b.setText(f"{label}  {n}" if n else label)
            b.setVisible(key == "all" or n > 0)
        if self.flt != "all" and not counts.get(self.flt):
            self.flt = "all"
        for key, b in self.filters.items():
            b.setChecked(key == self.flt)

        q = self.search.text().strip().lower()
        sel = [g for g in self.games
               if (self.flt == "all" or g["source"] == self.flt)
               and (not q or q in g["title"].lower() or q in SOURCE_LABEL.get(g["source"], "").lower())]

        cols = self._calc_cols()
        while self.grid.count():                      # убираем из сетки, но виджеты не уничтожаем
            self.grid.takeAt(0)
        for i in range(max(self._cols, cols) + 2):
            self.grid.setColumnStretch(i, 0)
        for i in range(self.grid.rowCount() + 2):
            self.grid.setRowStretch(i, 0)
        self._cols = cols
        alive = {g["id"] for g in self.games}
        want = {g["id"] for g in sel}
        for gid in list(self.card_cache):
            if gid not in alive:
                c = self.card_cache.pop(gid)
                c.setParent(None)
                c.deleteLater()
            elif gid not in want:
                self.card_cache[gid].hide()
        self.cards = []
        for i, g in enumerate(sel):
            sig = (g["title"], g["source"], g["installed"], g.get("cover"), g.get("exe"))
            c = self.card_cache.get(g["id"])
            if c is None or c.sig != sig:
                if c is not None:
                    c.setParent(None)
                    c.deleteLater()
                c = Card(g, self.net)
                c.sig = sig
                c.playRequested.connect(self.on_play)
                c.settingsRequested.connect(self.show_game_menu)
                self.card_cache[g["id"]] = c
            c.g = g
            c.show()
            self.cards.append(c)
            self.grid.addWidget(c, i // cols, i % cols, Qt.AlignTop | Qt.AlignLeft)
        self.grid.setColumnStretch(cols, 1)
        self.grid.setRowStretch(len(sel) // cols + 1, 1)
        self._queue_covers()

        if self._scanning and not self.games:
            self.stack.setCurrentIndex(PAGE_LOADER)
        elif not sel:
            if not self.games:
                self.empty_lbl.setText("Игры не найдены")
                self.empty_sub.setText("Добавь игру вручную: выбери .exe, ярлык или перетащи файл в окно.\n"
                                       "Не видит Steam/Epic? Нажми «Диагностика» (Ctrl+D) и пришли открывшийся файл.")
                self.empty_btn.show()
                self.diag_btn.show()
            else:
                self.diag_btn.hide()
                self.empty_lbl.setText("Ничего не найдено")
                self.empty_sub.setText("Попробуй другой запрос или фильтр.")
                self.empty_btn.hide()
            self.stack.setCurrentIndex(PAGE_EMPTY)
        else:
            self.stack.setCurrentIndex(PAGE_GRID)
        if not self._scanning:
            self.set_status(f"{len(sel)} игр(а) из {len(self.games)}")

    # ── действия
    def on_play(self, g):
        try:
            via = launch(g)
            self.flash(f"▶ «{g['title']}» запущена ({via})")
            if self.overlay:
                self.overlay.game_launched(g)
                QTimer.singleShot(900, self.showMinimized)     # лаунчер уходит в панель задач, оверлей остаётся
        except Exception as ex:                    # noqa: BLE001
            self.flash(f"не запустилось: {ex}", 7000)

    def show_game_menu(self, g: dict, pos: QPoint):
        m = glass_menu(self)
        head = m.addAction("Источник игры")
        head.setEnabled(False)
        cur = g["source"]
        for key, label in SOURCES:
            a = m.addAction(QIcon(source_pixmap(key, 16)), label + ("    ✓" if key == cur else ""))
            a.triggered.connect(lambda _=False, k=key: self.change_source(g, k))
        base = g.get("base_source")
        if base and base != cur:
            m.addSeparator()
            a = m.addAction(f"Вернуть как было: {SOURCE_LABEL.get(base, base)}")
            a.triggered.connect(lambda _=False: self.change_source(g, None))
        m.addSeparator()
        a = m.addAction("Переименовать…")
        a.triggered.connect(lambda _=False: self.rename_game(g))
        if self.overlay is not None:
            a = m.addAction("Скрипты…")
            a.triggered.connect(lambda _=False: self.overlay.open_scripts(g))
        if g.get("base_title") and g["base_title"] != g["title"]:
            a = m.addAction("Вернуть название: " + (g["base_title"][:30] + ("…" if len(g["base_title"]) > 30 else "")))
            a.triggered.connect(lambda _=False: self.set_title(g, None))
        m.addSeparator()
        a = m.addAction("Показать в папке")
        a.setEnabled(bool(g.get("exe") and os.path.exists(g["exe"])))
        a.triggered.connect(lambda _=False: self.reveal_game(g))
        a = m.addAction("Убрать из библиотеки")
        a.triggered.connect(lambda _=False: self.remove_game(g))
        m.exec(pos)

    def change_source(self, g: dict, key: str | None):
        STORE.set_source(g["id"], key if key and key != g.get("base_source") else None)
        apply_override(g)
        self.apply()
        self.flash(f"«{g['title']}» — источник: {SOURCE_LABEL.get(g['source'], g['source'])}")

    def rename_game(self, g: dict):
        new = AskText.ask(self, "Переименовать игру", g["title"])
        if new is not None:
            self.set_title(g, new.strip() or None)

    def set_title(self, g: dict, title: str | None):
        STORE.set_title(g["id"], title if title and title != g.get("base_title") else None)
        apply_override(g)
        self.apply()
        self.flash(f"название: «{g['title']}»")

    def reveal_game(self, g: dict):
        try:
            reveal(g)
        except Exception as ex:                    # noqa: BLE001
            self.flash(f"не открылось: {ex}")

    def remove_game(self, g: dict):
        STORE.hide(g["id"])
        self.games = [x for x in self.games if x["id"] != g["id"]]
        self.apply()
        self.flash(f"«{g['title']}» убрана из библиотеки")

    # ── добавление игры вручную
    def ask_source(self, pos: QPoint) -> str:
        m = glass_menu(self)
        head = m.addAction("Откуда эта игра?")
        head.setEnabled(False)
        chosen = {"v": "manual"}
        for key, label in SOURCES:
            a = m.addAction(QIcon(source_pixmap(key, 16)), label)
            a.triggered.connect(lambda _=False, k=key: chosen.update(v=k))
        m.exec(pos)
        return chosen["v"]

    def add_game(self):
        start = str(Path.home() / "Desktop")
        paths, _ = QFileDialog.getOpenFileNames(self, tr("Выбери игру или ярлык"), start,
                                                tr("Игры и ярлыки (*.exe *.lnk *.url);;Все файлы (*.*)"))
        if paths:
            self.add_paths(paths, self.btn_add.mapToGlobal(QPoint(0, self.btn_add.height() + 6)))

    def add_paths(self, paths: list[str], pos: QPoint):
        games = [manual_game(p) for p in paths]
        src = None
        if any(g["source"] == "manual" for g in games):          # спрашиваем источник, только если не определили сами
            src = self.ask_source(pos)
        added, notes = [], []
        for g in games:
            STORE.add_manual(g)
            if g["source"] == "manual":
                STORE.set_source(g["id"], src if src and src != "manual" else None)
            else:
                notes.append(SOURCE_LABEL.get(g["source"], g["source"]))
            apply_override(g)
            self.games = [x for x in self.games if x["id"] != g["id"]]
            self.games.insert(0, g)
            added.append(g["title"])
        self.flt = "all"
        self.search.clear()
        self.apply()
        how = f"определена: {notes[0]}, запуск через магазин" if notes else SOURCE_LABEL.get(src or "manual", "")
        self.flash(f"добавлено: {', '.join(added[:2])}{'…' if len(added) > 2 else ''} · {how}", 6500)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        files = [u.toLocalFile() for u in e.mimeData().urls()]
        files = [f for f in files if f.lower().endswith((".exe", ".lnk", ".url"))]
        if files:
            self.add_paths(files, self.mapToGlobal(e.position().toPoint()))

    # ── окно
    def resizeEvent(self, e):
        if not hasattr(self, "_rt"):
            self._rt = QTimer(self)
            self._rt.setSingleShot(True)
            self._rt.timeout.connect(self._relayout)
        self._wall = None
        self._rt.start(160)
        super().resizeEvent(e)

    def _calc_cols(self) -> int:
        # по ширине окна: viewport скрытой страницы (загрузка) хранит устаревший размер
        avail = self.width() - 28 - 40 - 2 - 9 - 8
        return max(1, (avail + GAP) // (CARD_W + GAP))

    def _relayout(self):
        self._wall = None                              # после ресайза пересобираем обои в хорошем качестве
        self.update()
        if self._calc_cols() != self._cols and self.games:
            self.apply()

    def closeEvent(self, e):
        CANCEL.set()                               # обрываем скан; daemon-поток не держит процесс
        if self.overlay:
            self.overlay.shutdown()
        QApplication.quit()
        e.accept()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and e.position().y() < 74:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)
            e.accept()

    def mouseReleaseEvent(self, e):
        self._drag = None


def enable_acrylic(win):
    """Win11 22H2+: DWMWA_SYSTEMBACKDROP_TYPE -> настоящее размытие рабочего стола."""
    if not IS_WIN:
        return
    import ctypes
    from ctypes import wintypes

    class MARGINS(ctypes.Structure):
        _fields_ = [("cxLeftWidth", ctypes.c_int), ("cxTopHeight", ctypes.c_int),
                    ("cxRightWidth", ctypes.c_int), ("cyBottomHeight", ctypes.c_int)]

    try:
        hwnd = wintypes.HWND(int(win.winId()))
        val = ctypes.c_int(4)                       # 4 = DWMSBT_TABBEDWINDOW (acrylic-like)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 38, ctypes.byref(val), ctypes.sizeof(val))
        m = MARGINS(-1, -1, -1, -1)                 # растянуть композицию DWM на всё окно
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(m))
    except Exception:                               # noqa: BLE001
        pass


def _setup_runtime():
    """Без консоли (pythonw / exe): stdout/stderr = None → пишем в %TEMP%\\AuroraLauncher\\launcher.log.
    Лишние предупреждения Qt про геометрию окон (по одному на кадр анимации!) отбрасываем: на Windows запись
    в консоль медленная и замораживала анимацию оверлея."""
    f = None
    try:
        log = Path(tempfile.gettempdir()) / "AuroraLauncher" / "launcher.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        if log.exists() and log.stat().st_size > 400_000:
            log.write_text("", encoding="utf-8")
        f = open(log, "a", encoding="utf-8", buffering=1)
    except OSError:
        pass
    if f:
        if sys.stdout is None:
            sys.stdout = f
        if sys.stderr is None:
            sys.stderr = f

        def hook(t, v, tb):
            import traceback
            f.write("".join(traceback.format_exception(t, v, tb)))
            f.flush()
        sys.excepthook = hook

    from PySide6.QtCore import qInstallMessageHandler
    noisy = ("Unable to set geometry", "QWindowsWindow::setGeometry", "propagateSizeHints", "window opacity")

    def qt_handler(_mode, _ctx, msg):
        if any(n in msg for n in noisy):
            return
        try:
            print("[qt]", msg)
        except Exception:                           # noqa: BLE001
            pass
    qInstallMessageHandler(qt_handler)


def _single_instance(on_show):
    """Вторая копия не нужна: она не получила бы горячую клавишу и держала бы фоновые потоки. Вторая копия
    просит первую показаться и завершается. Возвращает False, если этот процесс — лишний."""
    from PySide6.QtNetwork import QLocalServer, QLocalSocket
    name = "AuroraLauncher.single." + (os.environ.get("USERNAME") or "user")
    sock = QLocalSocket()
    sock.connectToServer(name)
    if sock.waitForConnected(400):
        sock.write(b"show")
        sock.flush()
        sock.waitForBytesWritten(400)
        return False
    QLocalServer.removeServer(name)
    srv = QLocalServer()
    srv.listen(name)

    def on_conn():
        c = srv.nextPendingConnection()
        if c:
            c.readyRead.connect(lambda: (c.readAll(), on_show()))
    srv.newConnection.connect(on_conn)
    QApplication.instance()._single_srv = srv
    return True


def main():
    _setup_runtime()
    if IS_WIN:                                   # своя иконка в панели задач, а не иконка python.exe
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Aurora.Launcher.1")
        except Exception:                        # noqa: BLE001
            pass
    app = QApplication(sys.argv)
    holder = {}
    if not _single_instance(lambda: holder["w"]._raise_self() if "w" in holder else None):
        print("[aurora] уже запущен — показываю первое окно")
        os._exit(0)
    app.setApplicationName("Aurora Launcher")
    app.setStyleSheet(QSS)
    icon = QIcon()
    for s in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(logo_pixmap(s))
    app.setWindowIcon(icon)
    w = Window()
    holder["w"] = w
    w.setWindowIcon(icon)
    if "--minimized" in sys.argv:                       # автозапуск с Windows: тихо в панель задач/трей
        w.showMinimized()
    else:
        w.show()
    if ACRYLIC:
        enable_acrylic(w)
    code = app.exec()
    CANCEL.set()
    try:
        sys.stdout.flush()
    except Exception:                               # noqa: BLE001  (в exe без консоли stdout = None)
        pass
    os._exit(code)                                  # гарантированно гасит процесс и консоль


if __name__ == "__main__":
    main()
