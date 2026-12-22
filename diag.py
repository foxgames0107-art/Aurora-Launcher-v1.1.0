"""
Диагностика сканера: py diag.py
Печатает, что именно видно на машине по каждому источнику. Ни чего не меняет.
"""
import os
import sys
from pathlib import Path

import launcher as L


def line(t=""):
    print(t, flush=True)


line("=" * 62)
line(f"Python   : {sys.version.split()[0]}  ({'64' if sys.maxsize > 2**32 else '32'}-bit)")
line(f"Platform : {sys.platform}  | IS_WIN={L.IS_WIN}")
line(f"HOME     : {Path.home()}")
line(f"Drives   : {L.fixed_drives()}")
line("=" * 62)

# 1. папки с ярлыками
line("\n[1] ЯРЛЫКИ")
up = Path.home()
cands = [up / "Desktop"]
for env, tail in (("OneDrive", "Desktop"), ("PUBLIC", "Desktop"),
                  ("ProgramData", "Microsoft/Windows/Start Menu/Programs"),
                  ("APPDATA", "Microsoft/Windows/Start Menu/Programs")):
    v = os.environ.get(env)
    if v:
        cands.append(Path(v) / tail)
for c in cands:
    n = 0
    if c.is_dir():
        try:
            n = sum(1 for p in c.rglob("*") if p.suffix.lower() in (".lnk", ".url"))
        except OSError as e:
            line(f"    ! {e}")
    flag = "OK " if c.is_dir() else "нет"
    line(f"  {flag} {str(c)[:56]:<58} ярлыков: {n}")

# 2. Steam
line("\n[2] STEAM")
SP = L.reg_read("SOFTWARE" + chr(92) + "Valve" + chr(92) + "Steam", "SteamPath")
line("  реестр SteamPath = " + repr(SP))
line(f"  папки с steamapps: {[str(x) for x in L.extra_game_roots()]}")
for lib in ([Path(SP)] if SP else []) + L.extra_game_roots():
    apps = lib / "steamapps"
    if apps.is_dir():
        a = list(apps.glob("appmanifest_*.acf"))
        line(f"  {str(apps)[:52]:<54} манифестов: {len(a)}")

# 3. Epic
line("\n[3] EPIC")
d = Path(os.environ.get("ProgramData", "")) / "Epic/EpicGamesLauncher/Data/Manifests"
if d.is_dir():
    n_item = len(list(d.glob("*.item")))
    n_man = len(list(d.glob("*.manifest")))
    line(f"  {d} -> *.item: {n_item}, *.manifest: {n_man}")
else:
    line(f"  {d} НЕ существует (Epic Games Launcher не запускался на этом ПК?)")
line(f"  папки Epic Games на дисках: {[str(x) for x in L.epic_dirs()]}")
try:
    eg = L.epic_games()
    line(f"  сканер нашёл Epic-игр: {len(eg)}")
    for g in eg[:25]:
        line(f"    · {g['title'][:34]:<36} {'exe' if g['exe'] else 'нет exe'}"
             f"{'' if g['installed'] else '  [не установлена]'}")
except Exception as e:  # noqa: BLE001
    line(f"  ! epic_games() упал: {type(e).__name__}: {e}")

# 4. GOG / Battle.net
line("\n[4] GOG / BATTLE.NET")
GOGK = L.reg_subkeys("SOFTWARE" + chr(92) + "GOG.com" + chr(92) + "Games")
line("  GOG keys        : " + str(GOGK[:8]))
BNET = [k for k, v in L.reg_all("SOFTWARE" + chr(92) + "Battle.net" + chr(92) + "Configuration")]
line("  BNet values     : " + str(BNET[:10]))

# 5. сам скоринг на реальных ярлыках
line("\n[5] ПОРОГИ ОТБОРА (почему ярлык мог быть отброшен)")
shown = 0
for base in [up / "Desktop"] + [Path(os.environ.get("APPDATA", "")) /
                                "Microsoft/Windows/Start Menu/Programs"]:
    if not base.is_dir():
        continue
    for p in base.rglob("*.lnk"):
        i = L.read_lnk(p)
        t = (i.get("target") or "").strip()
        if t and not os.path.isabs(t):
            t = str(p.parent / t)
        sc = L.game_score(p.stem, t if t and os.path.isfile(t) else None)
        line(f"  score={sc:>5.2f}  {' exe=' + str(Path(t).name) if t else 'цель НЕ найдена':<28} {p.stem[:34]}")
        shown += 1
        if shown > 14:
            break
    if shown > 14:
        break

# 6. полный прогон
line("\n[6] ПОЛНЫЙ ПРОБЕГ scan_all()")
import time
t0 = time.time()
games = L.scan_all()
line(f"  найдено: {len(games)} за {time.time() - t0:.1f} c")
if L.SCAN_LOG:
    line("  ошибки по источникам:")
    for e in L.SCAN_LOG:
        line(f"    ! {e}")
for g in games[:20]:
    line(f"  · {g['source']:<9} {g['title'][:32]:<34} {'exe' if g['exe'] else 'нет exe'}"
         f"{'  [не установлена]' if not g['installed'] else ''}")
line("\nПришли этот вывод целиком — подправлю пороги и пути под твою машину.")
