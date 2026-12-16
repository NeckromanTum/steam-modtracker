"""
Ядро трекера модов Steam Workshop: запросы к Steam, состав сборок, даты
обновлений модов, версия и обновления игры, рабочие и критически важные моды.

Используется приложением mod_tracker_app.pyw.
"""
import html
import json
import math
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

LOG_PATH = "tracker.log"   # приложение подменяет путь на %APPDATA%\SteamModTracker\app.log
UA = "steam-mod-tracker"
API = "https://api.steampowered.com/ISteamRemoteStorage"
BATCH = 100


def post(method, data, retries=3):
    body = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(f"{API}/{method}/v1/", data=body,
                                 headers={"User-Agent": UA})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)["response"]
        except Exception as e:
            if attempt == retries - 1:
                raise RuntimeError(f"Steam API {method}: {e}") from e
            time.sleep(3 * (attempt + 1))


def collection_items(collection_id, seen=None):
    """ID всех модов коллекции, включая вложенные коллекции."""
    seen = seen if seen is not None else set()
    if collection_id in seen:
        return []
    seen.add(collection_id)
    resp = post("GetCollectionDetails",
                {"collectioncount": 1, "publishedfileids[0]": collection_id})
    details = resp.get("collectiondetails", [{}])[0]
    if details.get("result") != 1:
        raise RuntimeError(f"Коллекция {collection_id} недоступна (result={details.get('result')})")
    ids = []
    for child in details.get("children", []):
        cid = str(child["publishedfileid"])
        if child.get("filetype") == 2:  # вложенная коллекция
            ids.extend(collection_items(cid, seen))
        else:
            ids.append(cid)
    return list(dict.fromkeys(ids))


def notify(title, text):
    """Всплывающее уведомление Windows (без сторонних модулей)."""
    if os.name != "nt":
        return
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "$n=New-Object System.Windows.Forms.NotifyIcon;"
        "$n.Icon=[System.Drawing.SystemIcons]::Information;$n.Visible=$true;"
        "$n.ShowBalloonTip(15000,$env:T_TITLE,$env:T_TEXT,'Info');"
        "Start-Sleep 16;$n.Dispose()"
    )
    env = dict(os.environ, T_TITLE=title, T_TEXT=text[:250])
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps],
                     env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


WORKSHOP = "https://steamcommunity.com/sharedfiles/filedetails/"

DEFAULT_CONFIG = {
    "collection": "",             # что отслеживает новый пользователь по умолчанию (пусто — ничего)
    "check_time": "12:00",
    "version_threshold": 0.5,     # доля обновлённых модов для «сборка работает на версии X»
    "max_items": 50,              # сколько сборок/модов можно отслеживать
}

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/131.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}


GAME_TTL = 3600              # как часто проверять обновления игры, с
DEPS_TTL = 7 * 86400         # как долго считать список зависимостей мода свежим
DEPS_RETRY = 3600
DEPS_PER_STEP = 1
DEPS_INTERVAL = 4            # не чаще одной страницы мастерской в 4 секунды

STATUS_ICON = {"ok": "✅", "old": "🕓", "bad": "⛔", "missing": "❌", "unknown": "❔"}
STATUS_TEXT = {"ok": "рабочий: обновлён после последнего обновления игры",
               "old": "не обновлялся после последнего обновления игры",
               "bad": "помечен тегом для другой версии игры",
               "missing": "удалён или скрыт автором",
               "unknown": "нет данных о версии игры"}

VERSION_RE = re.compile(r"(?<![\w.])(\d+(?:\.\d+){1,3})(?![\w.])")
UNSTABLE_RE = re.compile(r"pre-?release|unstable|beta|\brc\d*\b|preview|experimental|\btest"
                         r"|prepping|coming|upcoming|soon|roadmap|planned", re.I)
BUILD_TAG_RE = re.compile(r"^\s*build\s*(\d+)", re.I)
LIB_RE = re.compile(r"\b(?:lib|libs|library|framework|api|dependency|modding tools?|core library)\b", re.I)
REQ_RE = re.compile(r'id="RequiredItems">(.*?)</div>\s*</div>', re.S)


def log(msg):
    line = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    if sys.stdout:
        print(line, flush=True)
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def load_json(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path, data):
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(path + ".tmp", path)


def esc(s):
    return html.escape(str(s))


def fmt(ts):
    return datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M") if ts else "—"


def mod_link(fid, title, changelog=False):
    url = f"{WORKSHOP}changelog/{fid}" if changelog else f"{WORKSHOP}?id={fid}"
    return f'<a href="{url}">{esc(title)}</a>'


def parse_id(text):
    m = re.search(r"[?&]id=(\d+)", text) or re.fullmatch(r"\s*(\d{5,12})\s*", text)
    return m.group(1) if m else None


_ID_PARAM = re.compile(r"[?&](?:id|publishedfileid|appid)=(\d+)")
_ID_BARE = re.compile(r"(?<![\d/])\d{5,12}(?![\d.])")


def extract_ids(text):
    """Все ID из произвольного текста: ссылки ?id=, changelog/NNNN, голые числа."""
    if not text:
        return []
    found, seen = [], set()

    def add(v):
        v = str(v)
        if v not in seen:
            seen.add(v)
            found.append(v)

    for m in _ID_PARAM.finditer(text):
        add(m.group(1))
    for m in re.finditer(r"/sharedfiles/(?:filedetails/changelog|filedetails|sharedfile)/?(\d+)", text):
        add(m.group(1))
    # голые числа — только если в тексте нет параметров id= (иначе даты/версии попадут)
    if not _ID_PARAM.search(text):
        for m in _ID_BARE.finditer(text):
            add(m.group(0))
    return found


def http_get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def fetch_mods(ids):
    """{id: {title, updated, app, tags} или {missing: True}} для списка ID."""
    out = {}
    for i in range(0, len(ids), 100):
        chunk = ids[i:i + 100]
        data = {"itemcount": len(chunk)}
        data.update({f"publishedfileids[{n}]": fid for n, fid in enumerate(chunk)})
        for d in post("GetPublishedFileDetails", data).get("publishedfiledetails", []):
            fid = str(d["publishedfileid"])
            if d.get("result") != 1:
                out[fid] = {"title": f"[недоступен] {fid}", "updated": 0, "missing": True}
                continue
            out[fid] = {"title": d.get("title") or fid,
                        "updated": int(d.get("time_updated") or 0),
                        "app": int(d.get("consumer_app_id") or 0),
                        "tags": [t["tag"] for t in d.get("tags", []) if t.get("tag")]}
    return out


def resolve_item(fid):
    """Определяет, сборка это или мод, и к какой игре относится."""
    det = fetch_mods([fid]).get(fid)
    if not det or det.get("missing"):
        raise ValueError("Не нашёл это в Steam Workshop: предмет удалён, скрыт или ID неверный.")
    c = post("GetCollectionDetails", {"collectioncount": 1, "publishedfileids[0]": fid})
    c = (c.get("collectiondetails") or [{}])[0]
    kind = "collection" if c.get("result") == 1 and c.get("children") else "mod"
    return {"kind": kind, "title": det["title"], "app": det["app"], "mods": {}}


def fetch_game(app):
    """Название игры, номер и дата текущей (публичной) версии."""
    g = {"name": f"Игра {app}", "version": None, "updated": 0, "build": None}
    try:
        d = json.loads(http_get(f"https://store.steampowered.com/api/appdetails?appids={app}&filters=basic"))
        g["name"] = d[str(app)]["data"]["name"]
    except Exception as e:
        log(f"Steam Store {app}: {e}")
    try:
        d = json.loads(http_get(f"https://api.steamcmd.net/v1/info/{app}"))
        pub = d["data"][str(app)]["depots"]["branches"]["public"]
        g["updated"] = int(pub.get("timeupdated") or 0)
        g["build"] = str(pub.get("buildid") or "") or None
    except Exception as e:
        log(f"Сборка игры {app}: {e}")
    try:
        url = (f"https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid={app}"
               f"&count=30&maxlength=1&feeds=steam_community_announcements")
        news = json.loads(http_get(url)).get("appnews", {}).get("newsitems", [])
        for n in news:  # от новых к старым
            title = n.get("title", "")
            m = VERSION_RE.search(title)
            if m and not UNSTABLE_RE.search(title):
                g["version"] = m.group(1)
                if not g["updated"]:
                    g["updated"] = int(n.get("date") or 0)
                break
    except Exception as e:
        log(f"Новости игры {app}: {e}")
    return g


def fetch_required(fid):
    """Обязательные моды (Required items) со страницы мода."""
    page = http_get(f"{WORKSHOP}?id={fid}", BROWSER_HEADERS)
    m = REQ_RE.search(page)
    if not m and "workshopItemTitle" not in page:
        raise RuntimeError("неожиданная страница")
    return sorted(set(re.findall(r"filedetails/\?id=(\d+)", m.group(1)))) if m else []


def mod_status(m, g):
    if m.get("missing"):
        return "missing"
    major = g["version"].split(".")[0] if g.get("version") else None
    builds = {mm.group(1) for t in m.get("tags", []) for mm in [BUILD_TAG_RE.match(t)] if mm}
    if major and builds and major not in builds:
        return "bad"
    if not g.get("updated"):
        return "unknown"
    return "ok" if m["updated"] >= g["updated"] else "old"


def update_release(g, prev):
    """Определяет, что вышло: новая версия (Update) или хотфикс/патч (HotFix-N).

    Любая новая сборка игры в Steam — это обновление. Если номер версии из новостей
    (42.24) сменился — это новая версия, иначе — очередной хотфикс той же версии.
    """
    prev = prev or {}
    full = g.get("version") or prev.get("base")
    if not full:
        return
    parts = full.split(".")
    base = ".".join(parts[:2])
    patch = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
    if not prev.get("base") or base != prev["base"]:
        g["base"], g["hotfix"] = base, patch          # первое знакомство или новая версия
    elif g.get("build") == prev.get("build"):
        g["base"], g["hotfix"] = prev["base"], prev.get("hotfix", 0)  # ничего не вышло
    else:
        g["base"], g["hotfix"] = base, max(prev.get("hotfix", 0) + 1, patch)


def version_name(g):
    base = g.get("base") or g.get("version")
    if not base:
        return f"от {fmt(g.get('updated'))}"
    tag = f"HotFix-{g['hotfix']}" if g.get("hotfix") else f"Update: {base}"
    return f"{base} ({tag})"


def release_label(g):
    """Например: «Project Zomboid 42.24 (HotFix-1)» или «Project Zomboid 42.24 (Update: 42.24)»."""
    return f"{g['name']} {version_name(g)}"


def game_key(g):
    return g.get("build") or g.get("version") or str(g.get("updated") or "")


class Tracker:
    """Сборки и моды пользователей, проверка обновлений, игры, зависимости."""

    def __init__(self, cfg, data_path):
        self.cfg = cfg
        self.data_path = data_path
        self.data = self.migrate(load_json(data_path, {}))
        self.retry_at = 0
        self.daily_attempts = 0
        self.deps_pause = 0
        self.deps_next = 0
        self.games_next = 0
        self.save()

    @staticmethod
    def migrate(d):
        for k in ("items", "users", "games", "deps"):
            d.setdefault(k, {})
        d.setdefault("pending", [])
        return d

    def save(self):
        save_json(self.data_path, self.data)

    def trackers(self, iid):
        return [int(c) for c, u in self.data["users"].items() if iid in u["items"]]

    def gc_items(self):
        for iid in list(self.data["items"]):
            if not self.trackers(iid):
                del self.data["items"][iid]

    def game(self, app, force=False):
        if not app:
            return {"name": "неизвестная игра", "version": None, "updated": 0, "build": None}
        key = str(app)
        cached = self.data["games"].get(key)
        if cached and not force and time.time() - cached.get("fetched", 0) < GAME_TTL:
            return cached
        g = fetch_game(app)
        if cached:  # не теряем то, что не удалось получить в этот раз
            g = {k: g.get(k) or cached.get(k) for k in set(g) | set(cached)}
        update_release(g, cached)
        g["fetched"] = time.time()
        self.data["games"][key] = g
        return g

    def critical(self, iid):
        """{id мода: сколько модов сборки от него зависят} (0 — библиотека по названию)."""
        mods = self.data["items"][iid]["mods"]
        cnt = {}

        # 1. Ручные метки автора (если есть)
        author_crit = self.data["items"][iid].get("author_critical", [])
        for fid in author_crit:
            if fid in mods and not mods[fid].get("missing"):
                cnt[fid] = cnt.get(fid, 0)  # сохранить или установить 0

        # 2. Автоматические: RequiredItems зависимости
        for fid in mods:
            if fid in cnt:
                continue  # уже помечена автором
            for r in self.data["deps"].get(fid, {}).get("req", []):
                if r in mods and r != fid:
                    cnt[r] = cnt.get(r, 0) + 1

        # 3. Библиотеки по названию
        for fid, m in mods.items():
            if fid not in cnt and not m.get("missing") and LIB_RE.search(m.get("title", "")):
                cnt[fid] = 0

        return cnt

    def set_critical(self, iid, critical_ids):
        """Сохранить ручные метки критических модов автора сборки."""
        if iid not in self.data["items"]:
            raise ValueError(f"Сборка {iid} не найдена")
        mods = self.data["items"][iid]["mods"]
        # Валидация: только существующие моды
        valid = [fid for fid in critical_ids if fid in mods and not mods[fid].get("missing")]
        self.data["items"][iid]["author_critical"] = valid
        self.save()
        log(f"Критические моды сборки {iid}: {len(valid)} помечено")

    def export_critical(self, iid):
        """Экспортировать разметку критических модов в JSON для обмена."""
        if iid not in self.data["items"]:
            raise ValueError(f"Сборка {iid} не найдена")
        it = self.data["items"][iid]
        crit = self.critical(iid)
        return {
            "id": iid,
            "title": it.get("title", iid),
            "app": it.get("app"),
            "kind": it.get("kind"),
            "exported_at": datetime.now().isoformat(),
            "critical_mods": {fid: it["mods"][fid].get("title", fid) for fid in crit}
        }

    def deps_coverage(self, iid):
        mods = [f for f, m in self.data["items"][iid]["mods"].items() if not m.get("missing")]
        return sum(1 for f in mods if "req" in self.data["deps"].get(f, {})), len(mods)

    def deps_queue(self):
        now, q = time.time(), []
        for item in self.data["items"].values():
            if item.get("kind") != "collection":
                continue
            for fid, m in item["mods"].items():
                d = self.data["deps"].get(fid)
                if m.get("missing"):
                    continue
                if not d or now - d["at"] > (DEPS_TTL if "req" in d else DEPS_RETRY):
                    q.append(fid)
        return list(dict.fromkeys(q))

    def deps_step(self):
        """Понемногу собирает зависимости модов. True — если осталась работа."""
        if time.time() < self.deps_pause:
            return False
        q = self.deps_queue()
        if q and time.time() < self.deps_next:
            return True
        self.deps_next = time.time() + DEPS_INTERVAL
        for fid in q[:DEPS_PER_STEP]:
            try:
                self.data["deps"][fid] = {"req": fetch_required(fid), "at": time.time()}
            except Exception as e:
                old = self.data["deps"].get(fid, {})
                self.data["deps"][fid] = {**old, "at": time.time()}
                if isinstance(e, urllib.error.HTTPError) and e.code in (403, 429):
                    log(f"Steam ограничил загрузку страниц модов, пауза 30 минут ({e.code})")
                    self.deps_pause = time.time() + 1800
                    break
        if q:
            self.save()
        return len(q) > DEPS_PER_STEP

    def counts(self, item, g):
        c = dict.fromkeys(STATUS_ICON, 0)
        for m in item["mods"].values():
            c[mod_status(m, g)] += 1
        return c

    def ready(self, c):
        avail = c["ok"] + c["old"] + c["bad"]
        return bool(avail) and c["ok"] / avail >= float(self.cfg["version_threshold"])

    def check_item(self, iid):
        """Проверяет сборку/мод. Возвращает (отчёт для запросившего, сообщения для всех)."""
        item = self.data["items"][iid]
        if not item.get("app") or not item.get("title"):
            info = resolve_item(iid)
            item.update(kind=info["kind"], title=info["title"], app=info["app"])
        ids = collection_items(iid) if item["kind"] == "collection" else [iid]
        mods = fetch_mods(ids)
        old = item.get("mods") or {}
        first = not old
        for fid, m in mods.items():  # мод временно не отдан Steam — сохраняем прежние данные
            if m.get("missing") and fid in old and not old[fid].get("missing"):
                mods[fid] = old[fid]
        updated = sorted(((f, m) for f, m in mods.items()
                          if f in old and m["updated"] > old[f]["updated"]),
                         key=lambda x: -x[1]["updated"])
        added = [] if first else [(f, m) for f, m in mods.items() if f not in old]
        removed = [(f, old[f]) for f in old if f not in mods]
        item["mods"] = mods
        item["last_check"] = datetime.now().strftime("%d.%m.%Y %H:%M")

        g = self.game(item["app"])
        c, key = self.counts(item, g), game_key(g)
        coll = item["kind"] == "collection"
        what = "сборка" if coll else "мод"
        header = f"<b>{mod_link(iid, item['title'])}</b>"

        if first:
            item["announced"] = key if self.ready(c) and g.get("updated") else None
            return self.status_text(iid), []

        crit = self.critical(iid) if coll else {}
        lines = []
        if updated:
            lines.append(f"🔄 <b>Обновлено модов: {len(updated)}</b>" if coll else "🔄 <b>Мод обновлён</b>")
            for f, m in updated:
                mark = " ❗<i>критически важный</i>" if f in crit else ""
                lines.append(f"{STATUS_ICON[mod_status(m, g)]} {mod_link(f, m['title'], True)}"
                             f" — {fmt(m['updated'])}{mark}")
        if added:
            lines.append(f"\n➕ <b>Добавлено в сборку: {len(added)}</b>")
            lines += [f"• {mod_link(f, m['title'])}" for f, m in added]
        if removed:
            lines.append(f"\n➖ <b>Удалено из сборки: {len(removed)}</b>")
            lines += [f"• {mod_link(f, m['title'])}" for f, m in removed]

        msgs = []
        pend = [f for f in crit if mod_status(mods[f], g) != "ok"]
        if lines:
            if crit and pend and any(f in crit for f, _ in updated):
                lines.append(f"\n⚠️ Критически важных модов ещё не обновлено: {len(pend)} из {len(crit)}")
            msgs.append(header + "\n" + "\n".join(lines))

        if g.get("updated") and self.ready(c) and item.get("announced") != key:
            item["announced"] = key
            avail = c["ok"] + c["old"] + c["bad"]
            msgs.append(f"✅ <b>Теперь {what} {mod_link(iid, item['title'])} работает на версии "
                        f"{esc(version_name(g))}</b>"
                        + (f"\nРабочих модов: {c['ok']} из {avail}." if coll else ""))
        known, total = self.deps_coverage(iid) if coll else (0, 0)
        if (crit and not pend and known >= total and g.get("updated")
                and item.get("crit_done") != key):
            item["crit_done"] = key
            msgs.append(f"✅ <b>Все критически важные моды ({len(crit)}) сборки "
                        f"{mod_link(iid, item['title'])} обновлены под версию {esc(version_name(g))}</b>")

        alive = sum(1 for m in mods.values() if not m.get("missing"))
        report = "\n\n".join(msgs) if msgs else f"{header}\nОбновлений нет ({alive} модов)."
        return report, msgs

    def ensure_info(self, iid):
        """Дозаполняет игру и название, если их ещё нет в данных."""
        item = self.data["items"][iid]
        if item.get("app") and item.get("title"):
            return item
        try:
            info = resolve_item(iid)
            item.update(kind=info["kind"], title=info["title"], app=info["app"])
            self.save()
        except Exception as e:
            log(f"Не удалось получить сведения о {iid}: {e}")
        return item

    def status_text(self, iid):
        item = self.ensure_info(iid)
        g = self.game(item["app"])
        c = self.counts(item, g)
        coll = item["kind"] == "collection"
        avail = c["ok"] + c["old"] + c["bad"]
        game_line = f"<b>Игра:</b> {esc(release_label(g))}"
        if g.get("updated"):
            game_line += f"\n<b>Последнее обновление игры:</b> {fmt(g['updated'])}"
        lines = [f"<b>{'Сборка' if coll else 'Мод'}:</b> {mod_link(iid, item['title'])}", game_line]
        if coll:
            lines.append(f"Модов: {avail + c['unknown']}"
                         + (f" (ещё {c['missing']} удалены или скрыты)" if c["missing"] else ""))
        if not g.get("updated"):
            lines.append("Не удалось узнать дату текущей версии игры, совместимость не определена.")
        elif coll:
            pct = c["ok"] * 100 // avail if avail else 0
            lines += ["", "<b>Совместимость с текущей версией:</b>",
                      f"✅ рабочих (обновлены после обновления игры): {c['ok']} из {avail} ({pct}%)",
                      f"🕓 не обновлялись после обновления игры: {c['old']}"]
            if c["bad"]:
                lines.append(f"⛔ помечены тегом для другой версии: {c['bad']}")
            thr = float(self.cfg["version_threshold"])
            if self.ready(c):
                lines.append(f"Сборка работает на версии {esc(version_name(g))} ✅")
            else:
                need = math.ceil(thr * avail) - c["ok"]
                lines.append(f"Для перехода на версию {esc(version_name(g))} нужно {int(thr * 100)}% "
                             f"рабочих модов, осталось ещё {need}.")
            crit = self.critical(iid)
            known, total = self.deps_coverage(iid)
            lines.append("")
            if crit:
                pend = [f for f in crit if mod_status(item["mods"][f], g) != "ok"]
                lines.append(f"<b>Критически важных модов:</b> {len(crit)}, ещё не обновлены: {len(pend)}")
            if known < total:
                lines.append(f"Ищу зависимости между модами: проверено {known} из {total}.")
            elif not crit:
                lines.append("Модов, от которых зависят другие моды сборки, нет.")
        else:
            m = item["mods"].get(iid, {})
            st = mod_status(m, g) if m else "unknown"
            lines.append(f"Обновлён: {fmt(m.get('updated'))} — {STATUS_ICON[st]} {STATUS_TEXT[st]}")
        lines.append(f"\nПоследняя проверка: {item.get('last_check') or '—'}")
        return "\n".join(lines)

    def check_time(self):
        h, m = (self.data.get("check_time") or self.cfg["check_time"]).split(":")
        return int(h), int(m)

    def next_check(self):
        h, m = self.check_time()
        now = datetime.now()
        nxt = now.replace(hour=h, minute=m, second=0, microsecond=0)
        if self.data.get("last_daily") == now.strftime("%Y-%m-%d"):
            nxt += timedelta(days=1)
        elif nxt < now:
            nxt = now
        return nxt

    def daily_due(self):
        now = datetime.now()
        return (self.data["users"] and (now.hour, now.minute) >= self.check_time()
                and self.data.get("last_daily") != now.strftime("%Y-%m-%d")
                and time.time() >= self.retry_at)

    def check_games(self):
        """Раз в час проверяет игры отслеживаемых сборок; при обновлении игры пишет всем."""
        if time.time() < self.games_next:
            return
        self.games_next = time.time() + GAME_TTL
        apps = {it.get("app") for it in self.data["items"].values() if it.get("app")}
        for app in apps:
            try:
                g = self.game(app, force=True)
            except Exception as e:
                log(f"Игра {app}: {e}")
                continue
            key, seen = game_key(g), g.get("seen_key")
            if not key or key == seen:
                continue
            g["seen_key"] = key
            if seen is None:  # первое знакомство с игрой — уведомлять не о чем
                continue
            log(f"Обновление игры {g['name']}: {seen} -> {key}")
            head = (f"🎮 <b>Вышло обновление: {esc(release_label(g))}</b>"
                    + f"\nДата обновления: {fmt(g.get('updated'))}\n"
                    f"Рабочими теперь считаются моды, обновлённые после этой даты.")
            for iid, it in self.data["items"].items():
                if it.get("app") != app:
                    continue
                c = self.counts(it, g)
                avail = c["ok"] + c["old"] + c["bad"]
                body = (f"{head}\n\n{mod_link(iid, it['title'])}: рабочих модов {c['ok']} из {avail}"
                        if it["kind"] == "collection" else
                        f"{head}\n\nМод {mod_link(iid, it['title'])}: "
                        + ("рабочий ✅" if c["ok"] else "ещё не обновлён 🕓"))
                for chat in self.trackers(iid):
                    self.data["pending"].append([chat, body])
        self.save()

    def daily(self):
        self.gc_items()
        failed = 0
        for iid in list(self.data["items"]):
            try:
                _, msgs = self.check_item(iid)
            except Exception as e:
                log(f"Ошибка проверки {iid}: {e}")
                failed += 1
                continue
            for text in msgs:
                for chat in self.trackers(iid):
                    self.data["pending"].append([chat, text])
            self.save()
        tracked = {f for it in self.data["items"].values() for f in it["mods"]}
        self.data["deps"] = {f: d for f, d in self.data["deps"].items() if f in tracked}
        self.daily_attempts += 1
        if failed and self.daily_attempts < 3:
            self.retry_at = time.time() + 1800
            log(f"Не проверено {failed}, повтор через 30 минут")
        else:
            self.data["last_daily"] = datetime.now().strftime("%Y-%m-%d")
            self.daily_attempts = 0
            log(f"Ежедневная проверка: {len(self.data['items'])} сборок/модов, "
                f"{len(self.data['users'])} пользователей")
        self.save()

    def register(self, chat):
        """Новый пользователь (по умолчанию без сборок). Возвращает текст или None."""
        if str(chat) in self.data["users"]:
            return None
        self.data["users"][str(chat)] = {"items": [], "active": None}
        log(f"Новый пользователь: {chat}")
        default = str(self.cfg.get("collection") or "")
        if default:
            try:
                return self.track(chat, default)
            except Exception as e:
                log(f"Сборка по умолчанию {default}: {e}")
        self.save()
        return None

    def track(self, chat, iid):
        u = self.data["users"][str(chat)]
        if iid in u["items"]:
            u["active"] = iid
            self.save()
            return "Это уже отслеживается.\n\n" + self.status_text(iid)
        if len(u["items"]) >= int(self.cfg["max_items"]):
            return f"Можно отслеживать не больше {self.cfg['max_items']}. Удалите лишнее"
        if iid not in self.data["items"]:
            self.data["items"][iid] = resolve_item(iid)
            try:
                self.check_item(iid)
            except Exception:
                del self.data["items"][iid]
                raise
        u["items"].append(iid)
        u["active"] = iid
        self.save()
        kind = "сборку" if self.data["items"][iid]["kind"] == "collection" else "мод"
        return f"Отслеживаю {kind}. Сообщу, когда что-то обновится.\n\n" + self.status_text(iid)

    def track_many(self, chat, ids):
        """Добавляет несколько сборок/модов. Возвращает (добавлено, пропущено, ошибки)."""
        added, skipped, errors = [], [], []
        u = self.data["users"][str(chat)]
        for iid in ids:
            if iid in u["items"]:
                skipped.append(iid)
                continue
            if len(u["items"]) >= int(self.cfg["max_items"]):
                errors.append((iid, f"достигнут лимит {self.cfg['max_items']} сборок/модов"))
                break
            try:
                self.track(chat, iid)
                added.append(iid)
            except Exception as e:
                log(f"track_many {iid}: {e}")
                errors.append((iid, str(e)))
            self.save()
        return added, skipped, errors

    def active(self, chat):
        u = self.data["users"][str(chat)]
        if u.get("active") not in u["items"]:
            u["active"] = u["items"][0] if u["items"] else None
        return u["active"]
