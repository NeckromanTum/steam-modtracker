#!/usr/bin/env python3
"""
Трекер модов Steam Workshop — приложение для Windows 10/11.

Сборки и отдельные моды любых игр Steam Workshop: версия и дата обновления
игры, рабочие и не обновлённые моды, критически важные моды, ежедневная
проверка и уведомления Windows. Тёмная и светлая темы.

Данные хранятся в %APPDATA%\\SteamModTracker.
Параметры: --minimized (запуск свёрнутым), --data ФАЙЛ, --selftest СЕКУНДЫ,
--theme dark|light (только для проверки).
"""
import html
import json
import math
import os
import queue
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
import tkinter as tk
from tkinter import ttk, messagebox

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tracker_core as tb  # noqa: E402
from tracker_core import notify  # noqa: E402
try:
    from api_client import ServerClient
except ImportError:
    ServerClient = None  # при сборке EXE может не быть отдельно

APP_NAME = "Трекер модов Steam Workshop"
APP_VERSION = "1.1.0"
APP_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "SteamModTracker")
os.makedirs(APP_DIR, exist_ok=True)
tb.LOG_PATH = os.path.join(APP_DIR, "app.log")
DATA_PATH = os.path.join(APP_DIR, "app_data.json")
PREFS_PATH = os.path.join(APP_DIR, "settings.json")
STARTUP_LNK = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu",
                           "Programs", "Startup", "SteamModTracker.lnk")
LOCAL = 1          # единственный «пользователь» приложения в данных ядра
PORT = 47613       # защита от второго запуска
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NON_BMP = re.compile("[\U00010000-\U0010FFFF️]")
FONT = "Segoe UI"

STATUS_UI = {"ok": "●  Рабочий", "old": "●  Не обновлён", "bad": "●  Другая версия",
             "missing": "○  Удалён", "unknown": "○  Нет данных"}
ORDER = {"bad": 0, "old": 1, "unknown": 2, "missing": 3, "ok": 4}
FILTERS = [("Все моды", lambda r: True),
           ("Не обновлённые", lambda r: r[3] in ("old", "bad", "unknown")),
           ("Рабочие", lambda r: r[3] == "ok"),
           ("Критически важные", lambda r: r[4] is not None),
           ("Удалённые или скрытые", lambda r: r[3] == "missing")]

PALETTES = {
    "dark": {"bg": "#111318", "panel": "#1a1d24", "panel2": "#232833", "hover": "#2c3340",
             "border": "#2c3340", "fg": "#e7e9ee", "muted": "#8b94a5", "accent": "#4c8dff",
             "accent_hover": "#6aa0ff", "accent_dark": "#3a76e0", "good": "#3fb950",
             "warn": "#e3a23b", "bad": "#f0626a", "gray": "#6b7280", "select": "#27406b",
             "select_fg": "#ffffff", "entry": "#14171d", "row_alt": "#1e222a"},
    "light": {"bg": "#eef1f5", "panel": "#ffffff", "panel2": "#f1f3f7", "hover": "#e4e8ef",
              "border": "#d5dbe3", "fg": "#1d2330", "muted": "#5f6b7d", "accent": "#2f6fed",
              "accent_hover": "#4a82f0", "accent_dark": "#245ed1", "good": "#1a7f37",
              "warn": "#a36100", "bad": "#cf222e", "gray": "#8c959f", "select": "#d6e4ff",
              "select_fg": "#1d2330", "entry": "#ffffff", "row_alt": "#f7f9fb"},
}


def get_clipboard():
    """Читает буфер обмена через PowerShell — работает в модальных диалогах."""
    try:
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
            capture_output=True, text=True, timeout=3,
            creationflags=NO_WINDOW)
        return r.stdout.strip()
    except Exception:
        return ""


def plain(text):
    """HTML-разметка сообщений ядра -> обычный текст без эмодзи, которые не умеет Tk."""
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    text = NON_BMP.sub("", text)
    return re.sub(r"\n{2,}", "\n", text).strip()


def resource(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def load_prefs():
    try:
        with open(PREFS_PATH, encoding="utf-8") as f:
            p = json.load(f)
    except Exception:
        p = {}
    if p.get("theme") not in PALETTES:
        p["theme"] = "dark"   # тёмная тема по умолчанию
    return p


def save_prefs(p):
    try:
        with open(PREFS_PATH, "w", encoding="utf-8") as f:
            json.dump(p, f, ensure_ascii=False, indent=1)
    except Exception as e:
        tb.log(f"Не удалось сохранить настройки: {e}")


def set_titlebar(win, dark):
    """Тёмный или светлый заголовок окна Windows 10/11."""
    try:
        import ctypes
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):  # 20 — Windows 11 и новые 10, 19 — ранние сборки Windows 10
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), 4) == 0:
                break
    except Exception:
        pass


# ------------------------------------------------------------------ работа в фоне

class Worker(threading.Thread):
    """Вся работа с сетью и данными — в одном фоновом потоке, окно не зависает."""

    def __init__(self, out):
        super().__init__(daemon=True)
        self.out = out
        self.cmds = queue.Queue()
        self.bot = None
        self.last_pub = 0
        self.deps_seen = -1

    def post(self, *msg):
        self.out.put(msg)

    def run(self):
        try:
            self.init()
        except Exception as e:
            tb.log(f"Ошибка запуска: {e}")
            self.post("fatal", str(e))
            return
        while True:
            try:
                cmd = self.cmds.get(timeout=1)
            except queue.Empty:
                cmd = None
            try:
                if cmd:
                    self.do(*cmd)
                self.periodic()
            except Exception as e:
                tb.log(f"Ошибка: {e}")
                if cmd:
                    self.post("error", str(e))
                self.post("idle")

    def init(self):
        self.post("busy", "Загружаю данные…")
        # "collection": "" — новый пользователь начинает с пустого списка, без сборки по умолчанию
        cfg = {**tb.DEFAULT_CONFIG, "collection": "", "max_items": 50}
        self.bot = b = tb.Tracker(cfg, DATA_PATH)
        st = b.data.setdefault("app", {})
        st.setdefault("notify", True)
        st.setdefault("threshold", 0.5)
        cfg["version_threshold"] = st["threshold"]
        b.data.setdefault("app_events", [])
        if str(LOCAL) not in b.data["users"]:
            b.register(LOCAL)
            self.event("Добро пожаловать! Добавьте сборку или мод кнопкой «＋ Добавить сборку или мод».")
        b.save()
        self.publish()
        self.post("idle")

    def event(self, text, toast=False):
        t = plain(text)
        ev = self.bot.data["app_events"]
        ev.append({"t": datetime.now().strftime("%d.%m.%Y %H:%M"), "text": t})
        del ev[:-300]
        if toast and self.bot.data["app"].get("notify", True):
            lines = t.split("\n")
            try:
                notify(lines[0][:63], "\n".join(lines[1:])[:250] or lines[0])
            except Exception as e:
                tb.log(f"Уведомление Windows: {e}")

    def flush(self):
        p, got = self.bot.data["pending"], False
        while p:
            chat, text = p.pop(0)
            if chat == LOCAL:
                self.event(text, toast=True)
                got = True
        if got:
            self.bot.save()
        return got

    def periodic(self):
        b, changed = self.bot, False
        if b.data["users"][str(LOCAL)]["items"] and b.daily_due():
            self.post("busy", "Ежедневная проверка сборок…")
            b.daily()
            changed = True
            self.post("idle")
        before = b.games_next
        b.check_games()
        changed |= b.games_next != before
        b.deps_step()
        known = sum(1 for d in b.data["deps"].values() if "req" in d)
        if known != self.deps_seen and time.time() - self.last_pub > 10:
            changed = True
        changed |= self.flush()
        if changed:
            self.publish()

    def do(self, cmd, arg=None):
        b = self.bot
        u = b.data["users"][str(LOCAL)]
        if cmd == "add":
            iid = tb.parse_id(arg or "")
            if not iid:
                raise ValueError("Не вижу ссылки на Steam Workshop.\nНужна ссылка вида\n"
                                 f"{tb.WORKSHOP}?id=3844920553")
            self.post("busy", "Смотрю, что это…")
            res = b.track(LOCAL, iid)
            if res.startswith("Можно отслеживать"):
                raise ValueError(plain(res))
            self.event(f"Отслеживается: {b.data['items'][iid]['title']}")
            self.post("select", iid)
        elif cmd == "add_many":
            ids = tb.extract_ids(arg or "")
            if not ids:
                raise ValueError("Не найдено ссылок на Steam Workshop.")
            self.post("busy", f"Добавляю {len(ids)} сборок/модов…")
            added, skipped, errors = b.track_many(LOCAL, ids)
            msg = f"Добавлено: {len(added)}"
            if skipped:
                msg += f", уже отслеживается: {len(skipped)}"
            if errors:
                msg += f", ошибок: {len(errors)}"
            self.event(msg, toast=True)
            for iid in added[:3]:
                self.event(f"  ✓ {b.data['items'][iid]['title']}")
            for iid, err in errors[:3]:
                self.event(f"  ✗ {iid}: {err[:60]}")
            if added:
                self.post("select", added[0])
        elif cmd == "remove" and arg in u["items"]:
            title = b.data["items"][arg]["title"]
            u["items"].remove(arg)
            b.gc_items()
            self.event(f"Больше не отслеживается: {title}")
        elif cmd == "select" and arg in u["items"]:
            u["active"] = arg
        elif cmd == "check":
            ids = list(u["items"]) if arg is None else [arg]
            for n, iid in enumerate(ids, 1):
                title = b.data["items"][iid].get("title") or iid
                self.post("busy", f"Проверяю {n} из {len(ids)}: {title}")
                report, msgs = b.check_item(iid)
                for t in msgs:
                    self.event(t)
                if not msgs:
                    self.event(report)
                b.save()
        elif cmd == "settings":
            arg = dict(arg)
            if arg.get("check_time"):
                b.data["check_time"] = arg.pop("check_time")
            b.data["app"].update(arg)
            b.cfg["version_threshold"] = b.data["app"]["threshold"]
        elif cmd == "set_critical":
            iid, crit_ids = arg
            try:
                b.set_critical(iid, crit_ids)
                self.event(f"Критические моды сборки сохранены ({len(crit_ids)} модов)")
            except Exception as e:
                raise ValueError(f"Ошибка сохранения: {e}")
        b.save()
        self.publish()
        self.post("idle")

    def publish(self):
        b = self.bot
        items = []
        for iid in b.data["users"][str(LOCAL)]["items"]:
            if iid not in b.data["items"]:
                continue
            it = b.ensure_info(iid)
            g = b.game(it.get("app"))
            coll = it["kind"] == "collection"
            c = b.counts(it, g)
            crit = b.critical(iid) if coll else {}
            known, total = b.deps_coverage(iid) if coll else (0, 0)
            mods = [(fid, m.get("title") or fid, m.get("updated") or 0, tb.mod_status(m, g),
                     crit[fid] if fid in crit else None) for fid, m in it["mods"].items()]
            items.append({
                "id": iid, "title": it.get("title") or iid, "kind": it["kind"],
                "game": tb.release_label(g), "game_name": g.get("name") or "",
                "game_updated": g.get("updated") or 0, "version": tb.version_name(g),
                "counts": c, "ready": b.ready(c), "crit": crit,
                "author_crit": it.get("author_critical"),
                "crit_pending": [f for f in crit if tb.mod_status(it["mods"][f], g) != "ok"],
                "known": known, "total": total, "mods": mods, "last_check": it.get("last_check")})
        self.deps_seen = sum(1 for d in b.data["deps"].values() if "req" in d)
        self.last_pub = time.time()
        self.post("snap", {
            "items": items, "active": b.active(LOCAL), "next": b.next_check(),
            "check_time": "{:02d}:{:02d}".format(*b.check_time()),
            "threshold": float(b.cfg["version_threshold"]),
            "notify": b.data["app"].get("notify", True),
            "events": list(b.data["app_events"][-150:])})


# ------------------------------------------------------------------ автозапуск

def launch_target():
    if getattr(sys, "frozen", False):
        return sys.executable, "--minimized", os.path.dirname(sys.executable)
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    script = os.path.abspath(__file__)
    return (pyw if os.path.exists(pyw) else sys.executable), f'"{script}" --minimized', os.path.dirname(script)


def set_autostart(on):
    if not on:
        if os.path.exists(STARTUP_LNK):
            os.remove(STARTUP_LNK)
        return
    target, args, workdir = launch_target()
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:SMT_L);"
          "$s.TargetPath=$env:SMT_T;$s.Arguments=$env:SMT_A;$s.WorkingDirectory=$env:SMT_W;"
          "$s.WindowStyle=7;$s.Save()")
    env = dict(os.environ, SMT_L=STARTUP_LNK, SMT_T=target, SMT_A=args, SMT_W=workdir)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, check=True,
                   timeout=30, creationflags=NO_WINDOW, capture_output=True)


# ------------------------------------------------------------------ окно

class App:
    def __init__(self, root, minimized=False, theme=None):
        self.root = root
        self.q = queue.Queue()
        self.worker = Worker(self.q)
        self.snap = None
        self.sel = None
        self.sort = ("status", False)
        self.mods_sig = None
        self.events_sig = None
        self.prefs = load_prefs()
        if theme in PALETTES:
            self.prefs["theme"] = theme
        self.p = PALETTES[self.prefs["theme"]]
        self.style = ttk.Style()
        self.style.theme_use("clam")
        root.title(f"{APP_NAME} {APP_VERSION}")
        root.geometry("1260x800")
        root.minsize(1000, 640)
        try:
            self.icon = tk.PhotoImage(file=resource("icon.png"))
            root.iconphoto(True, self.icon)
        except Exception:
            pass
        self.build()
        self.apply_theme(self.prefs["theme"], save=False)
        root.after(30, lambda: set_titlebar(root, self.prefs["theme"] == "dark"))
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.worker.start()
        root.after(150, self.poll)
        if minimized:
            root.iconify()

    # ----- темы
    def toggle_theme(self):
        self.apply_theme("light" if self.prefs["theme"] == "dark" else "dark")

    def apply_theme(self, mode, save=True):
        p = self.p = PALETTES[mode]
        self.prefs["theme"] = mode
        if save:
            save_prefs(self.prefs)
        s, F = self.style, FONT
        self.root.configure(background=p["bg"])
        s.configure(".", background=p["bg"], foreground=p["fg"], fieldbackground=p["entry"],
                    bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"],
                    troughcolor=p["panel2"], focuscolor=p["accent"], selectbackground=p["select"],
                    selectforeground=p["select_fg"], insertcolor=p["fg"], font=(F, 10))
        s.configure("TFrame", background=p["bg"])
        s.configure("Card.TFrame", background=p["panel"])
        s.configure("Tile.TFrame", background=p["panel2"])
        s.configure("TLabel", background=p["bg"], foreground=p["fg"])
        s.configure("Muted.TLabel", background=p["bg"], foreground=p["muted"], font=(F, 9))
        for name, bg in (("Card", p["panel"]), ("Tile", p["panel2"])):
            s.configure(f"{name}.TLabel", background=bg, foreground=p["fg"])
            s.configure(f"Muted.{name}.TLabel", background=bg, foreground=p["muted"], font=(F, 9))
        s.configure("App.Card.TLabel", background=p["panel"], foreground=p["fg"], font=(F, 14, "bold"))
        s.configure("Logo.Card.TLabel", background=p["panel"], foreground=p["accent"], font=(F, 18, "bold"))
        s.configure("Title.Card.TLabel", background=p["panel"], foreground=p["fg"], font=(F, 16, "bold"))
        s.configure("Section.Card.TLabel", background=p["panel"], foreground=p["fg"], font=(F, 11, "bold"))
        s.configure("Good.Card.TLabel", background=p["panel"], foreground=p["good"], font=(F, 10, "bold"))
        s.configure("Warn.Card.TLabel", background=p["panel"], foreground=p["warn"], font=(F, 10, "bold"))
        for key in ("good", "warn", "bad", "accent"):
            s.configure(f"Big{key}.Tile.TLabel", background=p["panel2"], foreground=p[key], font=(F, 20, "bold"))
        s.configure("TButton", background=p["panel2"], foreground=p["fg"], bordercolor=p["border"],
                    lightcolor=p["panel2"], darkcolor=p["panel2"], padding=(14, 7), relief="flat", font=(F, 10))
        s.map("TButton", background=[("pressed", p["border"]), ("active", p["hover"])],
              lightcolor=[("active", p["hover"])], darkcolor=[("active", p["hover"])],
              foreground=[("disabled", p["muted"])])
        s.configure("Accent.TButton", background=p["accent"], foreground="#ffffff", lightcolor=p["accent"],
                    darkcolor=p["accent"], bordercolor=p["accent"], font=(F, 10, "bold"))
        s.map("Accent.TButton", background=[("pressed", p["accent_dark"]), ("active", p["accent_hover"])],
              lightcolor=[("active", p["accent_hover"])], darkcolor=[("active", p["accent_hover"])])
        s.configure("Ghost.TButton", background=p["panel"], lightcolor=p["panel"], darkcolor=p["panel"],
                    bordercolor=p["panel"], padding=(10, 6))
        s.map("Ghost.TButton", background=[("active", p["panel2"])],
              lightcolor=[("active", p["panel2"])], darkcolor=[("active", p["panel2"])])
        s.configure("Treeview", background=p["panel"], fieldbackground=p["panel"], foreground=p["fg"],
                    bordercolor=p["panel"], lightcolor=p["panel"], darkcolor=p["panel"], rowheight=30, font=(F, 10))
        s.map("Treeview", background=[("selected", p["select"])], foreground=[("selected", p["select_fg"])])
        s.configure("Treeview.Heading", background=p["panel2"], foreground=p["muted"], bordercolor=p["panel2"],
                    lightcolor=p["panel2"], darkcolor=p["panel2"], relief="flat", font=(F, 9, "bold"), padding=(8, 6))
        s.map("Treeview.Heading", background=[("active", p["hover"])])
        s.configure("Vertical.TScrollbar", background=p["panel2"], troughcolor=p["panel"], bordercolor=p["panel"],
                    lightcolor=p["panel2"], darkcolor=p["panel2"], arrowcolor=p["muted"], gripcount=0)
        s.map("Vertical.TScrollbar", background=[("active", p["hover"])])
        for name, color in (("Horizontal.TProgressbar", p["accent"]), ("Good.Horizontal.TProgressbar", p["good"])):
            s.configure(name, troughcolor=p["panel2"], background=color, bordercolor=p["panel2"],
                        lightcolor=color, darkcolor=color, thickness=10)
        for w in ("TEntry", "TCombobox", "TSpinbox"):
            s.configure(w, fieldbackground=p["entry"], foreground=p["fg"], background=p["panel2"],
                        bordercolor=p["border"], lightcolor=p["border"], darkcolor=p["border"],
                        arrowcolor=p["muted"], insertcolor=p["fg"], padding=5)
            s.map(w, bordercolor=[("focus", p["accent"])], lightcolor=[("focus", p["accent"])])
        s.map("TCombobox", fieldbackground=[("readonly", p["entry"])], foreground=[("readonly", p["fg"])],
              selectbackground=[("readonly", p["entry"])], selectforeground=[("readonly", p["fg"])])
        for w in ("TCheckbutton", "TRadiobutton"):
            s.configure(w, background=p["panel"], foreground=p["fg"], indicatorbackground=p["entry"],
                        indicatorforeground=p["accent"], upperbordercolor=p["border"], lowerbordercolor=p["border"])
            s.map(w, background=[("active", p["panel"])],
                  indicatorbackground=[("selected", p["entry"]), ("pressed", p["panel2"])])
        s.configure("TPanedwindow", background=p["bg"])
        s.configure("Sash", sashthickness=12, gripcount=0, background=p["bg"], lightcolor=p["bg"], bordercolor=p["bg"])
        for opt, val in (("background", p["entry"]), ("foreground", p["fg"]),
                         ("selectBackground", p["select"]), ("selectForeground", p["select_fg"])):
            self.root.option_add(f"*TCombobox*Listbox.{opt}", val)
        self.log.configure(background=p["panel"], foreground=p["fg"], insertbackground=p["fg"],
                           selectbackground=p["select"])
        self.log.tag_configure("time", foreground=p["muted"])
        for tv in (self.mods_tv, self.items_tv):
            tv.tag_configure("alt", background=p["row_alt"])
        for st, color in (("ok", p["good"]), ("old", p["warn"]), ("bad", p["bad"]),
                          ("missing", p["gray"]), ("unknown", p["muted"])):
            self.mods_tv.tag_configure(st, foreground=color)
        self.theme_btn.configure(text="☀  Светлая тема" if mode == "dark" else "☾  Тёмная тема")
        set_titlebar(self.root, mode == "dark")
        for w in self.root.winfo_children():
            if isinstance(w, tk.Toplevel):
                w.configure(background=p["panel"])
                set_titlebar(w, mode == "dark")

    # ----- построение интерфейса
    def build(self):
        root = self.root
        outer = ttk.Frame(root, padding=14)
        outer.pack(fill="both", expand=True)

        head = ttk.Frame(outer, style="Card.TFrame", padding=(16, 10))
        head.pack(fill="x")
        ttk.Label(head, text="◆", style="Logo.Card.TLabel").pack(side="left", padx=(0, 10))
        ttk.Label(head, text=APP_NAME, style="App.Card.TLabel").pack(side="left")
        ttk.Button(head, text="⚙  Настройки", style="Ghost.TButton", command=self.settings).pack(side="right")
        ttk.Button(head, text="🌐  Сервер", style="Ghost.TButton", command=self.server_dialog).pack(side="right", padx=(0, 4))
        self.theme_btn = ttk.Button(head, style="Ghost.TButton", command=self.toggle_theme)
        self.theme_btn.pack(side="right", padx=(0, 4))
        self.v_next = tk.StringVar()
        ttk.Label(head, textvariable=self.v_next, style="Muted.Card.TLabel").pack(side="right", padx=16)

        bar = ttk.Frame(outer, padding=(0, 12))
        bar.pack(fill="x")
        ttk.Button(bar, text="＋  Добавить сборку или мод", style="Accent.TButton", command=self.add).pack(side="left")
        ttk.Button(bar, text="Проверить выбранную", command=lambda: self.check(self.sel)).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="Проверить всё", command=lambda: self.check(None)).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="✕  Удалить", command=self.remove).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="⚙  Критические моды", command=self.author_dialog).pack(side="left", padx=(8, 0))
        ttk.Button(bar, text="📋  Режим автора", command=self.author_mode_dialog).pack(side="left", padx=(8, 0))

        status = ttk.Frame(outer, padding=(2, 8, 0, 0))
        status.pack(side="bottom", fill="x")
        self.v_status = tk.StringVar(value="Запуск…")
        ttk.Label(status, textvariable=self.v_status, style="Muted.TLabel").pack(side="left")
        self.busy_pb = ttk.Progressbar(status, mode="indeterminate", length=160)

        logc = ttk.Frame(outer, style="Card.TFrame", padding=(14, 10))
        logc.pack(side="bottom", fill="x", pady=(12, 0))
        ttk.Label(logc, text="Журнал событий", style="Section.Card.TLabel").pack(anchor="w", pady=(0, 6))
        lf = ttk.Frame(logc, style="Card.TFrame")
        lf.pack(fill="both", expand=True)
        self.log = tk.Text(lf, height=4, wrap="word", font=(FONT, 9), state="disabled", relief="flat",
                           borderwidth=0, highlightthickness=0, padx=4, pady=2)
        lsb = ttk.Scrollbar(lf, orient="vertical", command=self.log.yview)
        self.log.configure(yscrollcommand=lsb.set)
        lsb.pack(side="right", fill="y")
        self.log.pack(fill="both", expand=True)

        pane = ttk.PanedWindow(outer, orient="horizontal")
        pane.pack(fill="both", expand=True)

        left = ttk.Frame(pane, style="Card.TFrame", padding=12)
        ttk.Label(left, text="Мои сборки и моды", style="Section.Card.TLabel").pack(anchor="w", pady=(0, 8))
        lbox = ttk.Frame(left, style="Card.TFrame")
        lbox.pack(fill="both", expand=True)
        self.items_tv = ttk.Treeview(lbox, show="tree", selectmode="browse")
        self.items_tv.column("#0", width=250)
        isb = ttk.Scrollbar(lbox, orient="vertical", command=self.items_tv.yview)
        self.items_tv.configure(yscrollcommand=isb.set)
        isb.pack(side="right", fill="y")
        self.items_tv.pack(fill="both", expand=True)
        self.items_tv.bind("<<TreeviewSelect>>", self.on_item_select)
        self.items_tv.bind("<Button-3>", self.items_menu)
        ttk.Label(left, text="Правый клик — открыть в Steam, проверить, удалить",
                  style="Muted.Card.TLabel", wraplength=240).pack(anchor="w", pady=(8, 0))
        pane.add(left, weight=1)

        right = ttk.Frame(pane, padding=(0, 0, 0, 0))
        pane.add(right, weight=4)

        card = ttk.Frame(right, style="Card.TFrame", padding=(18, 14))
        card.pack(fill="x")
        self.v_title, self.v_game, self.v_verdict = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.v_crit, self.v_last = tk.StringVar(), tk.StringVar()
        ttk.Label(card, textvariable=self.v_title, style="Title.Card.TLabel", wraplength=820).pack(anchor="w")
        ttk.Label(card, textvariable=self.v_game, style="Muted.Card.TLabel", wraplength=820).pack(anchor="w", pady=(4, 0))
        tiles = ttk.Frame(card, style="Card.TFrame")
        tiles.pack(fill="x", pady=(12, 10))
        self.tiles, self.tile_caps = {}, {}
        specs = (("ok", "рабочих модов", "good"), ("old", "не обновлены", "warn"),
                 ("crit", "критически важных не обновлено", "bad"), ("pct", "готовность", "accent"))
        for n, (key, cap, color) in enumerate(specs):
            t = ttk.Frame(tiles, style="Tile.TFrame", padding=(14, 10))
            t.pack(side="left", fill="x", expand=True, padx=(0, 0 if n == len(specs) - 1 else 10))
            v, c = tk.StringVar(value="—"), tk.StringVar(value=cap)
            ttk.Label(t, textvariable=v, style=f"Big{color}.Tile.TLabel").pack(anchor="w")
            ttk.Label(t, textvariable=c, style="Muted.Tile.TLabel").pack(anchor="w")
            self.tiles[key], self.tile_caps[key] = v, c
        self.work_pb = ttk.Progressbar(card, maximum=100)
        self.work_pb.pack(fill="x", pady=(0, 10))
        self.verdict = ttk.Label(card, textvariable=self.v_verdict, style="Warn.Card.TLabel", wraplength=820)
        self.verdict.pack(anchor="w")
        ttk.Label(card, textvariable=self.v_crit, style="Muted.Card.TLabel").pack(anchor="w", pady=(4, 0))
        ttk.Label(card, textvariable=self.v_last, style="Muted.Card.TLabel").pack(anchor="w")

        mc = ttk.Frame(right, style="Card.TFrame", padding=(14, 12))
        mc.pack(fill="both", expand=True, pady=(12, 0))
        flt = ttk.Frame(mc, style="Card.TFrame")
        flt.pack(fill="x", pady=(0, 8))
        ttk.Label(flt, text="Моды", style="Section.Card.TLabel").pack(side="left", padx=(0, 16))
        self.v_filter = tk.StringVar(value=FILTERS[0][0])
        cb = ttk.Combobox(flt, textvariable=self.v_filter, values=[f[0] for f in FILTERS],
                          state="readonly", width=22)
        cb.pack(side="left", padx=(0, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self.render_mods(force=True))
        ttk.Label(flt, text="Поиск", style="Muted.Card.TLabel").pack(side="left", padx=(0, 6))
        self.v_search = tk.StringVar()
        self.v_search.trace_add("write", lambda *a: self.render_mods(force=True))
        ttk.Entry(flt, textvariable=self.v_search, width=28).pack(side="left")
        self.v_shown = tk.StringVar()
        ttk.Label(flt, textvariable=self.v_shown, style="Muted.Card.TLabel").pack(side="right")

        box = ttk.Frame(mc, style="Card.TFrame")
        box.pack(fill="both", expand=True)
        cols = {"status": ("СОСТОЯНИЕ", 150, "w"), "title": ("МОД", 340, "w"),
                "updated": ("ОБНОВЛЁН", 140, "center"), "crit": ("КРИТИЧЕСКИ ВАЖНЫЙ", 180, "w")}
        self.col_titles = {k: v[0] for k, v in cols.items()}
        self.mods_tv = ttk.Treeview(box, columns=list(cols), show="headings", selectmode="browse")
        for key, (text, width, anchor) in cols.items():
            self.mods_tv.heading(key, text=text, command=lambda k=key: self.sort_by(k))
            self.mods_tv.column(key, width=width, anchor=anchor, stretch=(key == "title"))
        sb = ttk.Scrollbar(box, orient="vertical", command=self.mods_tv.yview)
        self.mods_tv.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.mods_tv.pack(fill="both", expand=True)
        self.mods_tv.bind("<Double-1>", lambda e: self.open_mod(changelog=False))
        self.mods_tv.bind("<Button-3>", self.mods_menu)

    # ----- обмен с фоновым потоком
    def poll(self):
        try:
            while True:
                kind, *a = self.q.get_nowait()
                if kind == "snap":
                    self.snap = a[0]
                    self.render()
                elif kind == "busy":
                    self.set_busy(a[0])
                elif kind == "idle":
                    self.set_busy(None)
                elif kind == "select":
                    self.sel = a[0]
                elif kind in ("error", "fatal"):
                    self.set_busy(None)
                    text = a[0] if kind == "error" else f"Не удалось запустить проверку:\n{a[0]}"
                    messagebox.showerror(APP_NAME, text, parent=self.root)
                elif kind == "show":
                    self.root.deiconify()
                    self.root.lift()
                    self.root.focus_force()
        except queue.Empty:
            pass
        self.root.after(200, self.poll)

    def send(self, *cmd):
        self.worker.cmds.put(cmd)

    def set_busy(self, text):
        if text:
            self.v_status.set(text)
            if not self.busy_pb.winfo_ismapped():
                self.busy_pb.pack(side="left", padx=10)
                self.busy_pb.start(12)
        else:
            self.busy_pb.stop()
            self.busy_pb.pack_forget()
            self.v_status.set("Готово · обновления проверяются в фоне, пока приложение открыто или свёрнуто")

    # ----- отрисовка
    def current(self):
        if not self.snap:
            return None
        return next((it for it in self.snap["items"] if it["id"] == self.sel), None)

    def render(self):
        s = self.snap
        ids = [it["id"] for it in s["items"]]
        if self.sel not in ids:
            self.sel = s["active"] if s["active"] in ids else (ids[0] if ids else None)
        self.items_tv.delete(*self.items_tv.get_children())
        for n, it in enumerate(s["items"]):
            coll = it["kind"] == "collection"
            alive = sum(1 for m in it["mods"] if m[3] != "missing")
            label = f"{'▣' if coll else '◇'}  {NON_BMP.sub('', it['title'])}"
            label += f"   ·   {alive}" if coll else "   ·   мод"
            self.items_tv.insert("", "end", iid=it["id"], text=label, tags=("alt",) if n % 2 else ())
        if self.sel:
            self.items_tv.selection_set(self.sel)
            self.items_tv.see(self.sel)
        self.v_next.set(f"Проверка каждый день в {s['check_time']}  ·  следующая {s['next']:%d.%m %H:%M}"
                        if ids else "")
        self.render_detail()
        self.render_events()

    def set_tiles(self, values, caps=None):
        for k, v in values.items():
            self.tiles[k].set(v)
        for k, c in (caps or {}).items():
            self.tile_caps[k].set(c)

    def render_detail(self):
        it = self.current()
        default_caps = {"ok": "рабочих модов", "old": "не обновлены",
                        "crit": "критически важных не обновлено", "pct": "готовность"}
        if not it:
            self.v_title.set("Добро пожаловать!")
            self.v_game.set("Здесь пока пусто. Нажмите «＋ Добавить сборку или мод» и вставьте ссылку "
                            "на сборку или отдельный мод Steam Workshop — игра, состав сборки, даты "
                            "обновлений и совместимость модов определятся сами.")
            self.set_tiles(dict.fromkeys(self.tiles, "—"), default_caps)
            for v in (self.v_verdict, self.v_crit, self.v_last):
                v.set("")
            self.work_pb["value"] = 0
            self.render_mods(force=True)
            return
        c = it["counts"]
        avail = c["ok"] + c["old"] + c["bad"]
        pct = c["ok"] * 100 // avail if avail else 0
        coll = it["kind"] == "collection"
        self.v_title.set(NON_BMP.sub("", it["title"]))
        upd = (f"обновление игры {tb.fmt(it['game_updated'])}" if it["game_updated"]
               else "дата обновления игры неизвестна")
        kind = "Сборка" if coll else "Мод"
        self.v_game.set(f"{kind}  ·  {it['game']}  ·  {upd}"
                        + (f"  ·  удалены или скрыты: {c['missing']}" if c["missing"] else ""))
        if coll:
            crit = str(len(it["crit_pending"])) if it["crit"] else "0"
            self.set_tiles({"ok": f"{c['ok']} / {avail}", "old": str(c["old"] + c["bad"]),
                            "crit": crit, "pct": f"{pct}%"}, default_caps)
        else:
            st = it["mods"][0][3] if it["mods"] else "unknown"
            pct = 100 if st == "ok" else 0
            self.set_tiles({"ok": "да" if st == "ok" else "нет", "old": tb.fmt(it["mods"][0][2]) if it["mods"] else "—",
                            "crit": "—", "pct": f"{pct}%"},
                           {"ok": "мод рабочий", "old": "последнее обновление мода", "crit": "только для сборок",
                            "pct": "готовность"})
        self.work_pb["value"] = pct
        self.work_pb.configure(style="Good.Horizontal.TProgressbar" if it["ready"] else "Horizontal.TProgressbar")
        thr = self.snap["threshold"]
        if not it["game_updated"]:
            text, style = "Не удалось узнать дату обновления игры — совместимость не определена.", "Warn.Card.TLabel"
        elif it["ready"]:
            text, style = f"✔  {'Сборка работает' if coll else 'Мод работает'} на версии {it['version']}", "Good.Card.TLabel"
        elif coll:
            need = math.ceil(thr * avail) - c["ok"]
            text, style = (f"Для перехода на версию {it['version']} нужно {int(thr * 100)}% рабочих модов — "
                           f"осталось ещё {need}"), "Warn.Card.TLabel"
        else:
            text, style = "Мод ещё не обновлён после последнего обновления игры.", "Warn.Card.TLabel"
        self.v_verdict.set(text)
        self.verdict.configure(style=style)
        if coll:
            crit = (f"★  Критически важных модов: {len(it['crit'])}, не обновлены: {len(it['crit_pending'])}"
                    if it["crit"] else "★  Критически важных модов пока не найдено")
            if it["known"] < it["total"]:
                crit += f"   ·   зависимости проверены у {it['known']} из {it['total']}"
            self.v_crit.set(crit)
        else:
            self.v_crit.set("")
        self.v_last.set(f"Последняя проверка: {it['last_check'] or '—'}")
        self.render_mods()

    def render_mods(self, force=False):
        it = self.current()
        rows = it["mods"] if it else []
        flt = dict(FILTERS)[self.v_filter.get()]
        q = self.v_search.get().strip().lower()
        rows = [r for r in rows if flt(r) and (not q or q in r[1].lower())]
        key, rev = self.sort
        keys = {"status": lambda r: (ORDER[r[3]], -r[2]), "title": lambda r: r[1].lower(),
                "updated": lambda r: r[2], "crit": lambda r: (r[4] is None, -(r[4] or 0))}
        rows.sort(key=keys[key], reverse=rev)
        sig = (self.sel, key, rev, self.v_filter.get(), q, tuple(rows))
        if sig == self.mods_sig and not force:
            return
        self.mods_sig = sig
        tv = self.mods_tv
        top, sel = tv.yview()[0], tv.selection()
        tv.delete(*tv.get_children())
        for n, (fid, title, updated, st, crit) in enumerate(rows):
            ctext = "" if crit is None else (f"★  нужен модам: {crit}" if crit else "★  библиотека")
            tags = (st, "alt") if n % 2 else (st,)
            tv.insert("", "end", iid=fid, values=(STATUS_UI[st], NON_BMP.sub("", title),
                                                   tb.fmt(updated), ctext), tags=tags)
        if sel and tv.exists(sel[0]):
            tv.selection_set(sel[0])
        tv.yview_moveto(top)
        total = len(it["mods"]) if it else 0
        self.v_shown.set(f"Показано {len(rows)} из {total}" if it else "")
        for k, text in self.col_titles.items():
            tv.heading(k, text=text + ((" ▼" if rev else " ▲") if k == key else ""))

    def render_events(self):
        ev = self.snap["events"]
        sig = (len(ev), ev[-1]["t"] + ev[-1]["text"] if ev else "")
        if sig == self.events_sig:
            return
        self.events_sig = sig
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        for e in ev:
            self.log.insert("end", f"{e['t']}   ", "time")
            self.log.insert("end", e["text"].replace("\n", "\n                     ") + "\n")
        self.log.configure(state="disabled")
        self.log.see("end")

    def sort_by(self, key):
        cur, rev = self.sort
        self.sort = (key, not rev if cur == key else False)
        self.render_mods(force=True)

    # ----- действия
    def on_item_select(self, _e=None):
        sel = self.items_tv.selection()
        if sel and sel[0] != self.sel:
            self.sel = sel[0]
            self.send("select", self.sel)
            self.render_detail()

    def dialog(self, title):
        w = tk.Toplevel(self.root)
        w.withdraw()
        w.title(title)
        w.transient(self.root)
        w.resizable(False, False)
        w.configure(background=self.p["panel"])
        f = ttk.Frame(w, style="Card.TFrame", padding=22)
        f.pack(fill="both", expand=True)
        w.bind("<Escape>", lambda e: w.destroy())
        return w, f

    def show_dialog(self, w):
        w.update_idletasks()
        r = self.root
        x = r.winfo_rootx() + (r.winfo_width() - w.winfo_reqwidth()) // 2
        y = r.winfo_rooty() + (r.winfo_height() - w.winfo_reqheight()) // 3
        w.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        w.deiconify()
        set_titlebar(w, self.prefs["theme"] == "dark")
        w.grab_set()

    def author_mode_dialog(self):
        """Режим автора сборки: добавить свою сборку и пометить критические моды."""
        # Читаем буфер ДО открытия диалога — пока главное окно владеет фокусом
        initial_url = ""
        try:
            clip = self.root.clipboard_get()
            if clip and tb.extract_ids(clip) and len(clip) < 2000:
                initial_url = clip.strip()
        except tk.TclError:
            pass

        w, f = self.dialog("Режим автора сборки")
        w.resizable(True, True)
        w.geometry("700x560")

        ttk.Label(f, text="Режим автора сборки", style="Title.Card.TLabel").pack(anchor="w")
        if initial_url:
            hint = "Ссылка из буфера обмена подставлена автоматически. Нажмите «Добавить»."
        else:
            hint = "Добавьте свою сборку Steam Workshop и отметьте критически важные моды.\nКритические моды — те, без которых не работают другие моды сборки."
        ttk.Label(f, text=hint, style="Muted.Card.TLabel", justify="left").pack(anchor="w", pady=(6, 14))

        # Верхняя часть: добавить сборку
        add_f = ttk.Frame(f, style="Card.TFrame", padding=(12, 8))
        add_f.pack(fill="x", pady=(0, 10))
        ttk.Label(add_f, text="Ссылка на вашу сборку:", style="Card.TLabel").pack(anchor="w")
        url_row = ttk.Frame(add_f, style="Card.TFrame")
        url_row.pack(fill="x", pady=(6, 0))
        v_url = tk.StringVar(value=initial_url)
        url_e = ttk.Entry(url_row, textvariable=v_url, width=55)
        url_e.pack(side="left", fill="x", expand=True)

        def paste_url(e=None):
            clip = get_clipboard()
            if clip:
                url_e.delete(0, tk.END)
                url_e.insert(0, clip.strip())
            return "break"

        url_e.bind("<<Paste>>", paste_url)
        url_e.bind("<Control-v>", paste_url)
        url_e.bind("<Control-V>", paste_url)
        v_add_status = tk.StringVar()
        ttk.Label(add_f, textvariable=v_add_status, style="Muted.Card.TLabel").pack(anchor="w", pady=(4, 0))

        # Выбор сборки из уже добавленных
        my_colls = [it for it in (self.snap["items"] if self.snap else []) if it["kind"] == "collection"]
        if my_colls:
            ttk.Label(add_f, text="Или выберите из уже добавленных:", style="Muted.Card.TLabel").pack(anchor="w", pady=(8, 4))
            v_sel = tk.StringVar()
            cb = ttk.Combobox(add_f, textvariable=v_sel, state="readonly", width=60,
                              values=[f"{it['title'][:50]}  [{it['id']}]" for it in my_colls])
            cb.pack(anchor="w")

        # Нижняя часть: таблица модов
        ttk.Label(f, text="Отметьте критически важные моды:", style="Section.Card.TLabel").pack(anchor="w", pady=(10, 4))
        list_f = ttk.Frame(f)
        list_f.pack(fill="both", expand=True)
        sb2 = ttk.Scrollbar(list_f)
        sb2.pack(side="right", fill="y")
        tv = ttk.Treeview(list_f, columns=("crit", "title", "updated", "status"),
                          show="headings", selectmode="none", height=12, yscrollcommand=sb2.set)
        sb2.configure(command=tv.yview)
        tv.heading("crit", text="✓")
        tv.heading("title", text="МОД")
        tv.heading("updated", text="ОБНОВЛЁН")
        tv.heading("status", text="СТАТУС")
        tv.column("crit", width=28, anchor="center")
        tv.column("title", width=360)
        tv.column("updated", width=100, anchor="center")
        tv.column("status", width=120, anchor="center")
        tv.pack(fill="both", expand=True)

        v_count = tk.StringVar(value="Выберите сборку")
        ttk.Label(f, textvariable=v_count, style="Muted.Card.TLabel").pack(anchor="w", pady=(4, 0))

        current_iid = [None]
        checked = set()

        STATUS_LABEL = {"ok": "✓ рабочий", "old": "не обновлён", "bad": "другая версия",
                        "missing": "удалён", "unknown": "нет данных"}

        def load_collection(iid):
            current_iid[0] = iid
            checked.clear()
            # Загрузить уже сохранённые метки автора
            it_data = self.worker.bot.data["items"].get(iid) if self.worker.bot else None
            if it_data:
                for fid in (it_data.get("author_critical") or []):
                    checked.add(fid)
            # Найти сборку в snap
            snap_it = next((it for it in (self.snap["items"] if self.snap else []) if it["id"] == iid), None)
            tv.delete(*tv.get_children())
            if not snap_it:
                v_count.set("Нет данных о сборке — сначала добавьте её.")
                return
            crit_auto = set(snap_it.get("crit") or {})
            mods = [m for m in snap_it["mods"] if m[3] != "missing"]
            for fid, title, updated, st, _ in sorted(mods, key=lambda m: (m[0] not in checked, m[1].lower())):
                pre_check = fid in checked or fid in crit_auto
                if pre_check:
                    checked.add(fid)
                tv.insert("", "end", iid=fid,
                          values=("☑" if fid in checked else "☐",
                                  NON_BMP.sub("", title),
                                  tb.fmt(updated),
                                  STATUS_LABEL.get(st, st)))
            v_count.set(f"Отмечено критических: {len(checked)} из {len(mods)}")

        def toggle(e):
            fid = tv.identify_row(e.y)
            if not fid:
                return
            checked.symmetric_difference_update({fid})
            vals = tv.item(fid, "values")
            tv.item(fid, values=("☑" if fid in checked else "☐", vals[1], vals[2], vals[3]))
            snap_it = next((it for it in (self.snap["items"] if self.snap else []) if it["id"] == current_iid[0]), None)
            total = len([m for m in snap_it["mods"] if m[3] != "missing"]) if snap_it else 0
            v_count.set(f"Отмечено критических: {len(checked)} из {total}")

        tv.bind("<Button-1>", toggle)

        if my_colls:
            def on_coll_select(*_):
                idx = cb.current()
                if idx >= 0:
                    load_collection(my_colls[idx]["id"])
            cb.bind("<<ComboboxSelected>>", on_coll_select)

        def add_collection():
            text = v_url.get().strip()
            ids = tb.extract_ids(text)
            if not ids:
                v_add_status.set("✗ Не найдена ссылка на сборку")
                return
            iid = ids[0]
            v_add_status.set("Добавляю…")
            w.update()
            self.send("add_many", text)
            v_add_status.set(f"✓ Добавлено. Дождитесь загрузки и выберите сборку из списка.")

        ttk.Button(url_row, text="Добавить", command=add_collection).pack(side="left", padx=(8, 0))

        # Экспорт
        def export_crit():
            iid = current_iid[0]
            if not iid:
                messagebox.showwarning("Режим автора", "Сначала выберите сборку.", parent=w)
                return
            try:
                self.send("set_critical", (iid, list(checked)))
                data = self.worker.bot.export_critical(iid)
                import tkinter.filedialog as fd
                path = fd.asksaveasfilename(parent=w, defaultextension=".json",
                                            filetypes=[("JSON", "*.json"), ("Все файлы", "*.*")],
                                            initialfile=f"critical_{iid}.json")
                if path:
                    with open(path, "w", encoding="utf-8") as fout:
                        json.dump(data, fout, ensure_ascii=False, indent=2)
                    messagebox.showinfo("Режим автора", f"Экспортировано: {path}", parent=w)
            except Exception as e:
                messagebox.showerror("Режим автора", str(e), parent=w)

        btns = ttk.Frame(f, style="Card.TFrame")
        btns.pack(fill="x", pady=(12, 0))
        ttk.Button(btns, text="Сохранить метки", style="Accent.TButton",
                   command=lambda: self.send("set_critical", (current_iid[0], list(checked))) or messagebox.showinfo(
                       "Режим автора", "Критические моды сохранены.", parent=w) if current_iid[0] else None
                   ).pack(side="left")
        ttk.Button(btns, text="Экспортировать JSON", command=export_crit).pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="Закрыть", command=w.destroy).pack(side="right")

        self.show_dialog(w)
        w.after(50, url_e.focus_force)

    def author_dialog(self):
        """Редактирование критических модов выбранной сборки."""
        it = self.current()
        if not it or it["kind"] != "collection":
            messagebox.showwarning(APP_NAME, "Выберите сборку (не отдельный мод)", parent=self.root)
            return

        iid = it["id"]
        w, f = self.dialog(f"Критические моды: {it['title'][:50]}")

        # Список модов с чекбоксами
        ttk.Label(f, text="Отметьте критически важные моды:", style="Muted.Card.TLabel").pack(anchor="w", pady=(0, 10))

        lf = ttk.Frame(f)
        lf.pack(fill="both", expand=True, pady=(0, 12))
        sb = ttk.Scrollbar(lf)
        sb.pack(side="right", fill="y")

        tv = ttk.Treeview(lf, columns=("crit", "title", "updated"), show="headings", selectmode="none",
                          height=16, yscrollcommand=sb.set)
        sb.configure(command=tv.yview)
        tv.heading("crit", text="✓", command=lambda: None)
        tv.heading("title", text="МОД")
        tv.heading("updated", text="ОБНОВЛЁН")
        tv.column("crit", width=30, anchor="center")
        tv.column("title", width=400)
        tv.column("updated", width=100, anchor="center")
        tv.pack(fill="both", expand=True)

        # it["mods"] — кортежи (fid, title, updated, status, crit_count|None)
        mods = [m for m in it["mods"] if m[3] != "missing"]
        checked = set(it.get("author_crit") or it.get("crit") or {})
        v_count = tk.StringVar()

        def refresh_count():
            v_count.set(f"Отмечено: {len(checked)} из {len(mods)}")

        for fid, title, updated, _st, _c in sorted(mods, key=lambda m: (m[0] not in checked, m[1].lower())):
            tv.insert("", "end", iid=fid,
                      values=("☑" if fid in checked else "☐", NON_BMP.sub("", title), tb.fmt(updated)))
        refresh_count()

        def toggle_crit(e):
            fid = tv.identify_row(e.y)
            if not fid:
                return
            checked.symmetric_difference_update({fid})
            vals = tv.item(fid, "values")
            tv.item(fid, values=("☑" if fid in checked else "☐", vals[1], vals[2]))
            refresh_count()

        tv.bind("<Button-1>", toggle_crit)
        ttk.Label(f, textvariable=v_count, style="Muted.Card.TLabel").pack(anchor="w")

        # Кнопки
        btns = ttk.Frame(f, style="Card.TFrame")
        btns.pack(fill="x", pady=(12, 0))
        ttk.Button(btns, text="Отмена", command=w.destroy).pack(side="right")

        def save_crit():
            self.send("set_critical", (iid, [m[0] for m in mods if m[0] in checked]))
            w.destroy()

        ttk.Button(btns, text="Сохранить", style="Accent.TButton", command=save_crit).pack(side="right", padx=(0, 8))
        self.show_dialog(w)

    def add(self):
        # Читаем буфер ДО открытия диалога — пока главное окно владеет фокусом
        initial = ""
        try:
            clip = self.root.clipboard_get()
            if clip and tb.extract_ids(clip) and len(clip) < 2000:
                initial = clip.strip()
        except tk.TclError:
            pass
        w, f = self.dialog("Добавить сборку или мод")
        ttk.Label(f, text="Добавить сборку или мод", style="Title.Card.TLabel").pack(anchor="w")

        if initial:
            hint = "Ссылка из буфера обмена подставлена автоматически.\nПроверьте и нажмите «Добавить» или Enter."
        else:
            hint = "Скопируйте ссылку Steam Workshop и снова нажмите «＋ Добавить».\nИли введите ссылку вручную."
        ttk.Label(f, text=hint, style="Muted.Card.TLabel", justify="left").pack(anchor="w", pady=(6, 14))

        v = tk.StringVar(value=initial)
        v_preview = tk.StringVar(value="")

        # Text поле для ввода
        tf = ttk.Frame(f)
        tf.pack(fill="both", expand=True, pady=(0, 8))
        p = self.p
        t = tk.Text(tf, height=5, wrap="word", font=(FONT, 9), relief="flat", borderwidth=1,
                    background=p["entry"], foreground=p["fg"], insertbackground=p["fg"],
                    selectbackground=p["select"], selectforeground=p["select_fg"])
        t.pack(fill="both", expand=True, side="left")
        if initial:
            t.insert("1.0", initial)
            t.tag_add(tk.SEL, "1.0", tk.END)
        sb = ttk.Scrollbar(tf, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")

        def update_preview(*_):
            text = t.get("1.0", "end-1c")
            ids = tb.extract_ids(text)
            if ids:
                v_preview.set(f"✓ Найдено {len(ids)} ссылок: " + ", ".join(ids[:5]) + ("..." if len(ids) > 5 else ""))
            else:
                v_preview.set("Введите ссылку или ID мода")

        t.bind("<KeyRelease>", update_preview)
        update_preview()

        # Превью
        ttk.Label(f, textvariable=v_preview, style="Muted.Card.TLabel").pack(anchor="w", pady=(0, 12))
        ttk.Label(f, text=f"Пример: {tb.WORKSHOP}?id=3844920553", style="Muted.Card.TLabel").pack(anchor="w", pady=(0, 0))

        def ok(*_):
            text = t.get("1.0", "end-1c").strip()
            ids = tb.extract_ids(text)
            if not ids:
                messagebox.showerror("Добавить", "Не найдено ссылок на Steam Workshop.", parent=w)
                return
            self.send("add_many", text)
            w.destroy()

        btns = ttk.Frame(f, style="Card.TFrame")
        btns.pack(fill="x", pady=(18, 0))
        ttk.Button(btns, text="Отмена", command=w.destroy).pack(side="right")
        ttk.Button(btns, text="Добавить", style="Accent.TButton", command=ok).pack(side="right", padx=(0, 8))
        t.bind("<Control-Return>", ok)
        self.show_dialog(w)
        w.after(50, lambda: (t.focus_force(), t.mark_set(tk.INSERT, "end")))

    def check(self, iid):
        if not (self.snap and self.snap["items"]) or (iid is not None and not self.current()):
            return
        self.send("check", iid)

    def remove(self):
        it = self.current()
        if it and messagebox.askyesno(APP_NAME, f"Перестать отслеживать «{it['title']}»?", parent=self.root):
            self.send("remove", it["id"])

    def open_mod(self, changelog):
        sel = self.mods_tv.selection()
        if sel:
            webbrowser.open(f"{tb.WORKSHOP}changelog/{sel[0]}" if changelog else f"{tb.WORKSHOP}?id={sel[0]}")

    def popup(self, e, entries):
        p = self.p
        m = tk.Menu(self.root, tearoff=0, background=p["panel2"], foreground=p["fg"], borderwidth=0,
                    activebackground=p["select"], activeforeground=p["select_fg"], font=(FONT, 10))
        for label, cmd in entries:
            if label is None:
                m.add_separator()
            else:
                m.add_command(label=label, command=cmd)
        m.tk_popup(e.x_root, e.y_root)

    def mods_menu(self, e):
        row = self.mods_tv.identify_row(e.y)
        if row:
            self.mods_tv.selection_set(row)
            self.popup(e, [("Открыть страницу мода", lambda: self.open_mod(False)),
                           ("Открыть список изменений", lambda: self.open_mod(True)),
                           ("Копировать ссылку", lambda: self.copy(f"{tb.WORKSHOP}?id={row}"))])

    def items_menu(self, e):
        row = self.items_tv.identify_row(e.y)
        if row:
            self.items_tv.selection_set(row)
            self.popup(e, [("Открыть в Steam", lambda: webbrowser.open(f"{tb.WORKSHOP}?id={row}")),
                           ("Проверить сейчас", lambda: self.check(row)),
                           (None, None), ("Удалить", self.remove)])

    def copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)

    def server_dialog(self):
        """Диалог подключения к серверу SteamModTracker."""
        if ServerClient is None:
            messagebox.showerror(APP_NAME, "Модуль api_client недоступен.", parent=self.root)
            return

        saved = ServerClient.load_saved()
        connected = saved is not None
        v_url = tk.StringVar(value=saved.url if saved else "http://localhost:8080")
        v_status = tk.StringVar(value="Подключено ✓" if connected else "Не подключено")
        v_chat = tk.StringVar(value="")
        self._srv_proc = getattr(self, "_srv_proc", None)
        srv_running = self._srv_proc and self._srv_proc.poll() is None
        v_srv_status = tk.StringVar(value="Сервер запущен ✓" if srv_running else "Сервер не запущен")
        v_ip_info = tk.StringVar(value="")

        # Если сервер уже работает — сразу показываем IP
        if srv_running:
            import socket as _sock
            try:
                local_ip = _sock.gethostbyname(_sock.gethostname())
            except Exception:
                local_ip = "127.0.0.1"
            port_running = getattr(self, "_srv_port", "8080")
            v_ip_info.set(f"Ваш IP в сети: {local_ip}:{port_running}  •  Для доступа снаружи нужен проброс порта")

        w, f = self.dialog("Сервер")
        w.resizable(True, True)

        # Секция: запуск своего сервера
        srv_f = ttk.Frame(f, style="Card.TFrame", padding=(12, 8))
        srv_f.pack(fill="x", pady=(0, 14))
        ttk.Label(srv_f, text="Запустить собственный сервер", style="Section.Card.TLabel").pack(anchor="w")
        ttk.Label(srv_f, text="Запустите сервер на этом компьютере, чтобы другие\n"
                              "пользователи могли подключиться по сети.",
                  style="Muted.Card.TLabel", justify="left").pack(anchor="w", pady=(4, 8))
        port_row = ttk.Frame(srv_f, style="Card.TFrame")
        port_row.pack(anchor="w")
        ttk.Label(port_row, text="Порт:", style="Card.TLabel").pack(side="left")
        v_port = tk.StringVar(value="8080")
        ttk.Entry(port_row, textvariable=v_port, width=8).pack(side="left", padx=(8, 0))
        ttk.Label(srv_f, textvariable=v_srv_status, style="Muted.Card.TLabel").pack(anchor="w", pady=(6, 0))
        ttk.Label(srv_f, textvariable=v_ip_info, style="Muted.Card.TLabel").pack(anchor="w", pady=(2, 0))

        def start_server():
            import subprocess as sp
            port = v_port.get().strip() or "8080"

            # server.py лежит в папке server\ рядом с EXE (или рядом с .pyw при разработке)
            exe_dir = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.abspath(__file__))
            candidates = [
                os.path.join(exe_dir, "server", "server.py"),
                os.path.join(exe_dir, "..", "server", "server.py"),
                os.path.join(getattr(sys, "_MEIPASS", ""), "server", "server.py"),
            ]
            srv_py = next((os.path.normpath(p) for p in candidates if os.path.exists(p)), None)

            if not srv_py:
                messagebox.showerror("Сервер",
                    "Файл server\\server.py не найден рядом с приложением.\n\n"
                    "Убедитесь что папка server\\ лежит рядом с SteamModTracker.exe", parent=w)
                return

            tmp_cfg = os.path.join(APP_DIR, "server_run_config.json")
            with open(tmp_cfg, "w", encoding="utf-8") as fc:
                json.dump({"host": "0.0.0.0", "port": int(port),
                           "data_path": os.path.join(APP_DIR, "server_data.json"),
                           "max_users": 50, "log_path": os.path.join(APP_DIR, "server.log")}, fc)

            # Ищем Python
            py_candidates = [
                os.path.join(exe_dir, "python.exe"),
                "python",
                "py",
            ]
            py_exe = None
            for py in py_candidates:
                try:
                    r = sp.run([py, "--version"], capture_output=True, timeout=5)
                    if r.returncode == 0:
                        py_exe = py
                        break
                except Exception:
                    continue

            if not py_exe:
                messagebox.showerror("Сервер",
                    "Python не найден.\n\nСкачайте Python 3.10+ с python.org и установите его.", parent=w)
                return

            self._srv_proc = sp.Popen(
                [py_exe, srv_py, "--config", tmp_cfg],
                creationflags=NO_WINDOW)
            self._srv_port = port  # запоминаем порт для следующего открытия диалога
            import socket as _sock
            try:
                local_ip = _sock.gethostbyname(_sock.gethostname())
            except Exception:
                local_ip = "127.0.0.1"
            v_srv_status.set(f"Сервер запущен ✓  (порт {port})")
            v_url.set(f"http://localhost:{port}")
            v_ip_info.set(f"Ваш IP в сети: {local_ip}:{port}  •  Для доступа снаружи нужен проброс порта")
            # Автоматически обновляем статус раз в 2 секунды
            def watch_server():
                if not w.winfo_exists():
                    return
                alive = self._srv_proc and self._srv_proc.poll() is None
                if not alive:
                    v_srv_status.set("Сервер остановлен (процесс завершился)")
                    v_ip_info.set("")
                else:
                    w.after(2000, watch_server)
            w.after(2000, watch_server)

        def stop_server():
            if self._srv_proc and self._srv_proc.poll() is None:
                self._srv_proc.terminate()
                self._srv_proc = None
                v_srv_status.set("Сервер остановлен")

        srv_btns = ttk.Frame(srv_f, style="Card.TFrame")
        srv_btns.pack(anchor="w", pady=(8, 0))
        ttk.Button(srv_btns, text="Запустить сервер", style="Accent.TButton", command=start_server).pack(side="left")
        ttk.Button(srv_btns, text="Остановить", command=stop_server).pack(side="left", padx=(8, 0))

        ttk.Separator(f, orient="horizontal").pack(fill="x", pady=10)

        # Секция: подключение к серверу
        ttk.Label(f, text="Подключение к серверу", style="Section.Card.TLabel").pack(anchor="w")
        ttk.Label(f, text="Нажмите «Найти серверы» — приложение покажет доступные серверы\n"
                          "отсортированные по прогрессу сборок. Или введите URL вручную.",
                  style="Muted.Card.TLabel", justify="left").pack(anchor="w", pady=(4, 8))

        con_f = ttk.Frame(f, style="Card.TFrame", padding=(0, 4))
        con_f.pack(fill="x")
        ttk.Label(con_f, text="URL сервера", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=4)
        ttk.Entry(con_f, textvariable=v_url, width=38).grid(row=0, column=1, sticky="w", padx=(12, 0))
        ttk.Label(con_f, text="Gist ID каталога", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        v_gist = tk.StringVar(value=os.environ.get("SMT_CATALOG_GIST", ""))
        ttk.Entry(con_f, textvariable=v_gist, width=38).grid(row=1, column=1, sticky="w", padx=(12, 0))
        ttk.Label(con_f, text="Статус", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=4)
        ttk.Label(con_f, textvariable=v_status, style="Muted.Card.TLabel").grid(row=2, column=1, sticky="w", padx=(12, 0))

        if connected:
            try:
                me = saved.me()
                v_chat.set(f"chat_id: {me['chat_id']}  •  устройство: {me.get('device', '?')}")
            except Exception:
                v_chat.set("Сервер недоступен")
            ttk.Label(con_f, textvariable=v_chat, style="Muted.Card.TLabel").grid(
                row=3, column=0, columnspan=2, sticky="w", pady=(0, 4))

        # Список найденных серверов
        v_servers_label = tk.StringVar(value="")
        ttk.Label(f, textvariable=v_servers_label, style="Muted.Card.TLabel").pack(anchor="w", pady=(4, 0))
        srv_list_f = ttk.Frame(f)
        srv_list_f.pack(fill="x")
        srv_tv = ttk.Treeview(srv_list_f, columns=("name", "progress", "users", "url"),
                              show="headings", height=4, selectmode="browse")
        srv_tv.heading("name", text="Сервер")
        srv_tv.heading("progress", text="Прогресс")
        srv_tv.heading("users", text="Польз.")
        srv_tv.heading("url", text="URL")
        srv_tv.column("name", width=180)
        srv_tv.column("progress", width=80, anchor="center")
        srv_tv.column("users", width=60, anchor="center")
        srv_tv.column("url", width=200)
        srv_tv.pack(fill="x")
        srv_tv.pack_forget()  # скрыт пока не найдены серверы

        def find_servers():
            gist_id = v_gist.get().strip()
            if not gist_id:
                messagebox.showwarning("Серверы",
                    "Введите Gist ID каталога.\n\nЕго создаёт хост при первом запуске сервера\n"
                    "(с заполненным github_token и public_url в server_config.json).", parent=w)
                return
            v_servers_label.set("Ищу серверы…")
            w.update()
            try:
                sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__))))
                import catalog
                servers = catalog.best_servers(gist_id)
                srv_tv.delete(*srv_tv.get_children())
                if not servers:
                    v_servers_label.set("Серверов не найдено")
                    srv_tv.pack_forget()
                    return
                srv_tv.pack(fill="x")
                for s in servers:
                    prog = s.get("stats", {}).get("best_progress", 0)
                    users = s.get("stats", {}).get("users", 0)
                    srv_tv.insert("", "end", iid=s["server_id"],
                                  values=(s.get("name", s["server_id"][:8]),
                                          f"{prog:.0%}", users, s.get("url", "")))
                v_servers_label.set(f"Найдено серверов: {len(servers)}  •  Выберите и нажмите «Подключиться»")
                # Выбираем первый (лучший)
                first = srv_tv.get_children()
                if first:
                    srv_tv.selection_set(first[0])
                    url = srv_tv.item(first[0], "values")[3]
                    v_url.set(url)
            except Exception as e:
                v_servers_label.set(f"Ошибка: {e}")
                srv_tv.pack_forget()

        def on_srv_select(e):
            sel = srv_tv.selection()
            if sel:
                url = srv_tv.item(sel[0], "values")[3]
                v_url.set(url)

        srv_tv.bind("<<TreeviewSelect>>", on_srv_select)

        def connect():
            url = v_url.get().strip()
            if not url:
                messagebox.showerror("Сервер", "Укажите URL сервера или найдите через каталог.", parent=w)
                return
            v_status.set("Подключаюсь…")
            w.update()
            try:
                c = ServerClient(url)
                if not c.ping():
                    raise RuntimeError("Сервер недоступен")
                if not saved or saved.url != url:
                    result = c.register("SteamModTracker App")
                    c.save(result["chat_id"])
                    v_status.set(f"Подключено ✓  (chat_id: {result['chat_id']})")
                else:
                    me = saved.me()
                    v_status.set(f"Подключено ✓  (chat_id: {me['chat_id']})")
                messagebox.showinfo("Сервер", "Успешно подключено!", parent=w)
            except Exception as e:
                v_status.set(f"Ошибка: {e}")
                messagebox.showerror("Сервер", f"Не удалось подключиться:\n{e}", parent=w)

        def disconnect():
            ServerClient.clear_saved()
            v_status.set("Не подключено")

        btns = ttk.Frame(f, style="Card.TFrame")
        btns.pack(fill="x", pady=(14, 0))
        ttk.Button(btns, text="🔍  Найти серверы", command=find_servers).pack(side="left")
        ttk.Button(btns, text="Подключиться", style="Accent.TButton", command=connect).pack(side="left", padx=(8, 0))
        if connected:
            ttk.Button(btns, text="Выйти", command=disconnect).pack(side="left", padx=(8, 0))
        ttk.Button(btns, text="Закрыть", command=w.destroy).pack(side="right")
        self.show_dialog(w)

    def settings(self):
        snap = self.snap or {"check_time": "12:00", "threshold": 0.5, "notify": True}
        w, f = self.dialog("Настройки")
        ttk.Label(f, text="Настройки", style="Title.Card.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 14))
        v_theme = tk.StringVar(value=self.prefs["theme"])
        v_time = tk.StringVar(value=snap["check_time"])
        v_thr = tk.IntVar(value=int(round(snap["threshold"] * 100)))
        v_notify = tk.BooleanVar(value=snap["notify"])
        v_auto = tk.BooleanVar(value=os.path.exists(STARTUP_LNK))
        ttk.Label(f, text="Тема оформления", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=6)
        tf = ttk.Frame(f, style="Card.TFrame")
        tf.grid(row=1, column=1, sticky="w", padx=(12, 0))
        ttk.Radiobutton(tf, text="Тёмная", value="dark", variable=v_theme).pack(side="left")
        ttk.Radiobutton(tf, text="Светлая", value="light", variable=v_theme).pack(side="left", padx=(14, 0))
        ttk.Label(f, text="Время ежедневной проверки (ЧЧ:ММ)", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=6)
        ttk.Entry(f, textvariable=v_time, width=8).grid(row=2, column=1, sticky="w", padx=(12, 0))
        ttk.Label(f, text="Порог рабочих модов для перехода сборки\nна новую версию игры, %",
                  style="Card.TLabel", justify="left").grid(row=3, column=0, sticky="w", pady=6)
        ttk.Spinbox(f, from_=10, to=100, increment=5, textvariable=v_thr, width=6).grid(row=3, column=1, sticky="w", padx=(12, 0))
        ttk.Checkbutton(f, text="Показывать уведомления Windows об обновлениях",
                        variable=v_notify).grid(row=4, column=0, columnspan=2, sticky="w", pady=(10, 4))
        ttk.Checkbutton(f, text="Запускать вместе с Windows (свёрнутым)",
                        variable=v_auto).grid(row=5, column=0, columnspan=2, sticky="w", pady=4)
        ttk.Label(f, text=f"Данные приложения: {APP_DIR}", style="Muted.Card.TLabel").grid(
            row=6, column=0, columnspan=2, sticky="w", pady=(14, 0))

        def save():
            m = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", v_time.get())
            if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
                messagebox.showerror("Настройки", "Время нужно указать в формате ЧЧ:ММ, например 09:30.", parent=w)
                return
            try:
                thr = min(100, max(10, int(v_thr.get())))
            except (tk.TclError, ValueError):
                messagebox.showerror("Настройки", "Порог — число от 10 до 100.", parent=w)
                return
            try:
                set_autostart(v_auto.get())
            except Exception as e:
                messagebox.showerror("Настройки", f"Не удалось настроить автозапуск:\n{e}", parent=w)
                return
            self.send("settings", {"check_time": f"{int(m.group(1)):02d}:{m.group(2)}",
                                   "threshold": thr / 100, "notify": v_notify.get()})
            w.destroy()
            if v_theme.get() != self.prefs["theme"]:
                self.apply_theme(v_theme.get())

        btns = ttk.Frame(f, style="Card.TFrame")
        btns.grid(row=7, column=0, columnspan=2, sticky="e", pady=(18, 0))
        ttk.Button(btns, text="Сохранить", style="Accent.TButton", command=save).pack(side="left")
        ttk.Button(btns, text="Отмена", command=w.destroy).pack(side="left", padx=(8, 0))
        self.show_dialog(w)

    def on_close(self):
        ans = messagebox.askyesnocancel(
            APP_NAME, "Свернуть приложение, чтобы оно продолжало проверять обновления?\n\n"
                      "Да — свернуть, Нет — закрыть совсем.", parent=self.root)
        if ans is True:
            self.root.iconify()
        elif ans is False:
            self.root.destroy()


# ------------------------------------------------------------------ запуск

def single_instance():
    """Сокет-замок: второй экземпляр просто показывает окно первого."""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", PORT))
        s.listen(1)
        return s, False
    except OSError:
        s.close()
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=2).close()
        return None, True
    except OSError:
        return None, False


def listen(sock, q):
    while True:
        try:
            conn, _ = sock.accept()
            conn.close()
            q.put(("show",))
        except OSError:
            return


def main():
    global DATA_PATH
    args = sys.argv[1:]

    def opt(name):
        return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else None

    if opt("--data"):
        DATA_PATH = os.path.abspath(opt("--data"))
    selftest = int(opt("--selftest") or 0)
    sock, running = (None, False) if selftest else single_instance()
    if running:
        return
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # чёткий текст на экранах с масштабом
    except Exception:
        pass
    root = tk.Tk()
    app = App(root, minimized="--minimized" in args, theme=opt("--theme") if selftest else None)
    if sock:
        threading.Thread(target=listen, args=(sock, app.q), daemon=True).start()
    if selftest:
        root.after(selftest * 1000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
