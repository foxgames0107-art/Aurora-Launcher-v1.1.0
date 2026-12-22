"""
Мини-локализация Aurora Launcher: русский (язык исходников) <-> английский.

Все тексты в коде остаются русскими. Обёртки QLabel / QPushButton / QLineEdit / QPlainTextEdit / QMenu
переводят их при показе, а при смене языка `retranslate_all()` обновляет уже созданные виджеты.
Динамические строки («найдено новых игр: 3») переводятся по фрагментам: см. таблицу EN.
Нового текста в интерфейсе? Добавь строку в EN, и всё.

UI texts in the code are Russian. The wrapper widgets translate them on display; EN holds the translations
(fragment-based, so formatted strings work too). Add a line to EN for every new UI string.
"""
from __future__ import annotations

import re
import weakref

from PySide6.QtCore import QLocale
from PySide6.QtWidgets import QLabel as _QLabel
from PySide6.QtWidgets import QLineEdit as _QLineEdit
from PySide6.QtWidgets import QMenu as _QMenu
from PySide6.QtWidgets import QPlainTextEdit as _QPlainTextEdit
from PySide6.QtWidgets import QPushButton as _QPushButton

LANG = "ru"
_CYR = re.compile("[А-Яа-яЁё]")


def detect() -> str:
    return "ru" if QLocale.system().language() == QLocale.Russian else "en"


EN: dict[str, str] = {
    # ── источники / фильтры
    "Торрент": "Torrent", "Ярлык": "Shortcut", "Ярлыки": "Shortcuts", "Другое": "Other", "Веб": "Web",
    "Все игры": "All games", "Все": "All",
    "библиотека Steam": "Steam library", "из меню «Пуск»": "from Start menu", "с рабочего стола": "from desktop",
    "папка Epic Games": "Epic Games folder", "добавлена вручную": "added manually", "приложение": "app",
    "рабочий стол": "desktop", "меню «Пуск»": "Start menu", "магазин": "store", "через": "via",
    # ── главное окно
    "  Поиск по библиотеке…   (Ctrl+F)": "  Search library…   (Ctrl+F)",
    "＋  Добавить игру": "＋  Add game", "Оверлей": "Overlay", "Пересканировать (F5)": "Rescan (F5)",
    "Свернуть": "Minimize", "Закрыть (Esc)": "Close (Esc)", "Закрыть": "Close",
    "Панель поверх игры: плеер, таймер, напоминания, заметки": "In-game panel: player, timer, reminders, notes",
    "Панель поверх игры (в игре:": "In-game panel (hotkey:",
    "Язык / Language": "Язык / Language",
    "Ищу игры…": "Searching for games…", "Ищу игры:": "Searching:",
    "Steam · Epic Games · GOG · Battle.net · ярлыки": "Steam · Epic Games · GOG · Battle.net · shortcuts",
    "обновляю список…": "refreshing list…", "сканирую…": "scanning…",
    "найдено новых игр:": "new games found:", "ошибка скана:": "scan error:",
    "Игры не найдены": "No games found", "Диагностика": "Diagnostics", "диагностика не открылась:": "diagnostics did not open:",
    ". Ctrl+D — диагностика": ". Ctrl+D: diagnostics",
    "Добавь игру вручную: выбери .exe, ярлык или перетащи файл в окно.\nНе видит Steam/Epic? Нажми «Диагностика» (Ctrl+D) и пришли открывшийся файл.":
        "Add a game manually: pick an .exe or shortcut, or drag a file into the window.\nCan't see Steam/Epic? Press “Diagnostics” (Ctrl+D) and send the file that opens.",
    "Ничего не найдено": "Nothing found", "Попробуй другой запрос или фильтр.": "Try another query or filter.",
    " игр(а) из ": " games of ", "запущена": "launched", "не запустилось:": "failed to launch:",
    "протокол (запасной путь)": "protocol (fallback)", "нет цели запуска": "nothing to launch",
    "путь к игре неизвестен": "game path is unknown",
    "Настройки игры: источник, папка, убрать": "Game settings: source, folder, remove",
    "не найдена на диске": "not found on disk", "▶  Играть": "▶  Play",
    "Отмена": "Cancel", "Сохранить": "Save",
    "Источник игры": "Game source", "Вернуть как было:": "Restore:", "Переименовать…": "Rename…",
    "Скрипты…": "Scripts…", "Вернуть название:": "Restore name:", "Показать в папке": "Show in folder",
    "Убрать из библиотеки": "Remove from library", "источник:": "source:", "Переименовать игру": "Rename game",
    "название:": "name:", "не открылось:": "failed to open:", "убрана из библиотеки": "removed from library",
    "Откуда эта игра?": "Where is this game from?", "Выбери игру или ярлык": "Choose a game or shortcut",
    "Игры и ярлыки (*.exe *.lnk *.url);;Все файлы (*.*)": "Games and shortcuts (*.exe *.lnk *.url);;All files (*.*)",
    ", запуск через магазин": ", launches via the store", "определена:": "detected:", "добавлено:": "added:",
    "Открыть лаунчер": "Open launcher", "Выход": "Quit",
    # ── оверлей: общее
    "Настройки оверлея": "Overlay settings", "Горячая клавиша": "Hotkey",
    "Подсказка при запуске игры": "Hint when a game starts", "Открыть лог оверлея": "Open overlay log",
    "Условия использования": "Terms of use", "Закрепить эту вкладку поверх экрана": "Pin this tab on screen",
    "Открепить": "Unpin", "Обзор": "Overview", "Таймер": "Timer", "Напоминания": "Reminders", "Заметки": "Notes",
    "Скрипты": "Scripts", "Система": "System", "Плеер": "Player",
    "Нажми": "Press", ", чтобы открыть панель оверлея": " to open the overlay panel",
    "Оверлей доступен из лаунчера (кнопка «Оверлей»)": "The overlay is available from the launcher (Overlay button)",
    "Оверлей теперь открывается по": "The overlay now opens with",
    "занята другой программой: оверлей всё равно откроется, но та программа тоже получит нажатие":
        "is used by another program: the overlay will still open, but that program receives the keypress too",
    " занята другой программой (или запущена вторая копия лаунчера). Оверлей всё равно откроется; другую клавишу можно выбрать в ⚙ оверлея":
        " is used by another program (or a second launcher copy is running). The overlay will still open; you can pick another key in the overlay ⚙",
    "Пора отдохнуть": "Time for a break", "Ты в игре уже": "You have been playing for",
    ". Встань, разомни шею и посмотри вдаль 20 секунд.": ". Stand up, stretch your neck and look into the distance for 20 seconds.",
    "Скриншот сохранён": "Screenshot saved", "Не удалось сохранить скриншот": "Could not save screenshot",
    # ── плеер
    "Ничего не играет": "Nothing is playing", "Включи YouTube, Яндекс Музыку или Spotify": "Play something on YouTube, Yandex Music or Spotify",
    "Яндекс Музыку": "Yandex Music", "Яндекс Музыка": "Yandex Music", "Яндекс Браузер": "Yandex Browser",
    "VK Музыка": "VK Music",
    "Выбрать источник (браузер, Яндекс Музыка, Spotify…)": "Choose source (browser, Yandex Music, Spotify…)",
    "Закрепить мини-плеер на окне игры": "Pin mini player on screen", "Тише": "Quieter", "Громче": "Louder",
    "Предыдущий": "Previous", "Следующий": "Next", "Что управлять": "What to control",
    "Автоматически (то, что играет)": "Automatic (whatever is playing)", "Пока нет активных плееров": "No active players yet",
    "пауза": "paused", "Без названия": "Untitled", "  ·  выбран вручную": "  ·  chosen manually",
    "Плеер работает только в Windows.": "The player works on Windows only.",
    "Без обложки и перемотки (pip install winsdk добавит их). Название и кнопки работают.":
        "No cover art or seeking (pip install winsdk adds them). Title and buttons work.",
    "Определяю трек по заголовкам окон": "Detecting the track from window titles",
    " (pip install winsdk — тогда будут обложка и прогресс)": " (pip install winsdk adds cover art and progress)",
    ". Кнопки работают.": ". Buttons work.", "нет winsdk": "no winsdk",
    # ── таймер / напоминания / заметки / обзор
    "Секундомер": "Stopwatch", "Своё время, мин:": "Custom time, min:", "Старт": "Start", "Сброс": "Reset",
    "Пауза": "Pause", "Продолжить": "Resume", "осталось": "remaining", "секундомер": "stopwatch",
    "Время вышло:": "Time is up:", " мин": " min", "Выключено": "Off", "Каждые": "Every",
    "Напоминание о перерыве": "Break reminder",
    "Пока играешь, раз в N минут всплывёт напоминание отдохнуть глазам.": "While you play, a reminder to rest your eyes pops up every N minutes.",
    "Новое напоминание": "New reminder", "О чём напомнить?": "What should I remind you about?", "Через": "In",
    "Во сколько": "At time", "  Добавить": "  Add", "Напоминаний нет": "No reminders",
    "Напоминаний пока нет.\nДобавь своё: оно появится поверх игры в нужный момент.":
        "No reminders yet.\nAdd one: it will pop up over your game at the right time.",
    "Напоминание": "Reminder", "Удалить": "Delete", "сейчас": "now", "Пропущенное напоминание": "Missed reminder",
    "Заметки по игре: коды от дверей, билды, квесты, ссылки…\nСохраняются сами.":
        "Game notes: door codes, builds, quests, links…\nSaved automatically.",
    "Заметки ·": "Notes ·", "Общие заметки": "General notes", "Сейчас в игре": "Now playing", "время сессии": "session time",
    "  Скриншот": "  Screenshot", "Лаунчер": "Launcher", "Игра не выбрана": "No game selected",
    "Процессор": "CPU", "Память": "Memory", "Сейчас": "Now", "   ·   Esc — закрыть": "   ·   Esc to close",
    "Открыть/закрыть панель:": "Open/close the panel:",
    # ── скрипты
    "Скрипты шлют нажатия и движения мыши. В играх с античитом (Fortnite, Valorant…) это может привести к бану: там их не включай.":
        "Scripts send key presses and mouse movement. In games with anti-cheat (Fortnite, Valorant…) this can get you banned: do not enable them there.",
    "Добавить .py": "Add .py", "Новый  ▾": "New  ▾", "Папка": "Folder",
    "Здесь появятся сообщения скриптов…": "Script messages will appear here…",
    "Скрипты недоступны (нет scripting.py)": "Scripts are unavailable (scripting.py is missing)",
    "Общие скрипты · запускаются вместе с любой игрой": "Global scripts · start with any game", "Скрипты ·": "Scripts ·",
    "Скриптов пока нет. «Новый» создаст из шаблона, «Добавить .py» подключит твой файл.":
        "No scripts yet. “New” creates one from a template, “Add .py” attaches your file.",
    " Для скриптов на все игры сразу открой оверлей кнопкой в лаунчере без выбора игры.":
        " For scripts that apply to all games, open the overlay from the launcher button without picking a game.",
    "Отвязать от игры": "Detach from game", "Запустить": "Run", "Стоп": "Stop", "Автозапуск:": "Autostart:",
    "вкл": "on", "выкл": "off", "Изменить": "Edit", "Выбери скрипт Python": "Choose a Python script",
    "Не открылось": "Could not open",
    "«gg» в чат на одну кнопку": "“gg” in chat on one key",
    "Minecraft: вниз, взять блок, прыжок, поставить, вернуть прицел": "Minecraft: look down, pick block, jump, place, look back",
    "Автокликер: клавиша включает/выключает": "Autoclicker: a key toggles it on/off", "Пустой скрипт": "Empty script",
    "Скрипт упал": "Script crashed", "Скрипт": "Script", "запущен": "started", "остановлен": "stopped",
    "жду события (клавиши/таймеры)…": "waiting for events (keys/timers)…", "файл не найден": "file not found",
    "ОШИБКА в обработчике": "ERROR in handler", "ОШИБКА": "ERROR", "ВКЛ": "ON",
    "неизвестная клавиша:": "unknown key:",
}

_RULES = [
    (re.compile(r"^в (\d\d:\d\d)  ·  через ([\d:]+)$"), r"at \1  ·  in \2"),
    (re.compile(r"^было в (\d\d:\d\d)$"), r"was at \1"),
    (re.compile(r"^в (\d\d:\d\d)$"), r"at \1"),
]
_rx: re.Pattern | None = None


def _build():
    global _rx
    parts = []
    for k in sorted(EN, key=len, reverse=True):
        pat = re.escape(k)
        if k[0].isalpha():
            pat = r"(?<![А-Яа-яЁё])" + pat
        if k[-1].isalpha():
            pat += r"(?![А-Яа-яЁё])"
        parts.append(pat)
    _rx = re.compile("|".join(parts))


_build()
_cache: dict[str, str] = {}


def tr(s: str) -> str:
    if LANG != "en" or not s or not _CYR.search(s):
        return s
    hit = _cache.get(s)
    if hit is not None:
        return hit
    out = None
    for rx, rep in _RULES:
        if rx.match(s):
            out = rx.sub(rep, s)
            break
    if out is None:
        out = _rx.sub(lambda m: EN[m.group(0)], s)
    if len(_cache) > 4000:
        _cache.clear()
    _cache[s] = out
    return out


_REG: "weakref.WeakSet" = weakref.WeakSet()


def set_lang(lang: str):
    global LANG
    LANG = "en" if lang == "en" else "ru"
    _cache.clear()


def retranslate_all():
    for w in list(_REG):
        try:
            w.retranslate()
        except RuntimeError:                      # C++-объект уже удалён
            pass


class QLabel(_QLabel):
    def __init__(self, *a, **k):
        ru = a[0] if a and isinstance(a[0], str) else ""
        super().__init__(*a, **k)
        self._ru, self._tip = ru, ""
        _REG.add(self)
        if ru:
            super().setText(tr(ru))

    def setText(self, t):
        self._ru = t if isinstance(t, str) else ""
        super().setText(tr(t) if isinstance(t, str) else t)

    def setToolTip(self, t):
        self._tip = t
        super().setToolTip(tr(t))

    def retranslate(self):
        if self._ru:
            super().setText(tr(self._ru))
        if self._tip:
            super().setToolTip(tr(self._tip))


class QPushButton(_QPushButton):
    def __init__(self, *a, **k):
        ru = a[0] if a and isinstance(a[0], str) else ""
        super().__init__(*a, **k)
        self._ru, self._tip = ru, ""
        _REG.add(self)
        if ru:
            super().setText(tr(ru))

    def setText(self, t):
        self._ru = t
        super().setText(tr(t))

    def setToolTip(self, t):
        self._tip = t
        super().setToolTip(tr(t))

    def retranslate(self):
        if self._ru:
            super().setText(tr(self._ru))
        if self._tip:
            super().setToolTip(tr(self._tip))


class QLineEdit(_QLineEdit):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._ph = ""
        _REG.add(self)

    def setPlaceholderText(self, t):
        self._ph = t
        super().setPlaceholderText(tr(t))

    def retranslate(self):
        if self._ph:
            super().setPlaceholderText(tr(self._ph))


class QPlainTextEdit(_QPlainTextEdit):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self._ph = ""
        _REG.add(self)

    def setPlaceholderText(self, t):
        self._ph = t
        super().setPlaceholderText(tr(t))

    def retranslate(self):
        if self._ph:
            super().setPlaceholderText(tr(self._ph))


class QMenu(_QMenu):
    """Меню строятся на лету, поэтому переводим текст пунктов при добавлении."""

    def addAction(self, *a):
        return super().addAction(*[tr(x) if isinstance(x, str) else x for x in a])


def apply_language(lang: str, store=None):
    """Сменить язык: запомнить в настройках и обновить уже показанные виджеты."""
    set_lang(lang)
    if store is not None:
        store.data.setdefault("settings", {})["lang"] = LANG
        store.save()
    retranslate_all()
