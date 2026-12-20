"""
Центральный каталог серверов SteamModTracker.

Каждый сервер при запуске публикует себя в общий GitHub Gist.
Клиенты читают Gist и выбирают сервер с наилучшим прогрессом.

Формат записи в каталоге:
{
  "server_id": "uuid",        # уникальный ID сервера
  "url": "http://1.2.3.4:8080",
  "name": "Мой сервер",       # опционально
  "stats": {
    "users": 3,
    "items": 12,
    "best_progress": 0.72     # лучший % рабочих модов среди всех сборок
  },
  "published_at": "2026-12-20T12:00:00",
  "version": "1.1.0"
}

CATALOG_GIST_ID — ID публичного Gist где хранится catalog.json.
Его можно создать один раз вручную или через API.
"""
import json
import os
import time
import uuid
import urllib.request
import urllib.error
from datetime import datetime, timezone

CATALOG_GIST_ID = os.environ.get("SMT_CATALOG_GIST", "")
CATALOG_GIST_FILE = "smt_servers.json"
GITHUB_API = "https://api.github.com"
CATALOG_TTL = 300   # секунд — как долго запись считается свежей
SERVER_ID_FILE = None  # подставляется из app


def _gh_request(method, path, body=None, token=None):
    url = f"{GITHUB_API}{path}"
    data = json.dumps(body).encode() if body else None
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "SteamModTracker/1.1.0",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return json.loads(r.read().decode()), r.status
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode()).get("message", str(e))
        except Exception:
            detail = str(e)
        raise RuntimeError(f"GitHub API {e.code}: {detail}") from None


def get_catalog(gist_id=None):
    """Получить список серверов из каталога. Возвращает [] при ошибке."""
    gid = gist_id or CATALOG_GIST_ID
    if not gid:
        return []
    try:
        data, _ = _gh_request("GET", f"/gists/{gid}")
        content = data["files"].get(CATALOG_GIST_FILE, {}).get("content", "[]")
        servers = json.loads(content)
        # Фильтруем устаревшие записи
        cutoff = time.time() - CATALOG_TTL * 12  # 1 час
        fresh = [s for s in servers if _ts(s.get("published_at", "")) > cutoff]
        return fresh
    except Exception:
        return []


def _ts(iso):
    """ISO timestamp -> unix. Возвращает 0 при ошибке."""
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0


def publish_server(url, token, gist_id=None, name="", stats=None, server_id=None):
    """Добавить/обновить запись сервера в каталоге. Возвращает gist_id."""
    gid = gist_id or CATALOG_GIST_ID
    sid = server_id or str(uuid.uuid4())

    entry = {
        "server_id": sid,
        "url": url,
        "name": name or url,
        "stats": stats or {},
        "published_at": datetime.now(timezone.utc).isoformat(),
        "version": "1.1.0",
    }

    if gid:
        # Обновить существующий Gist
        try:
            data, _ = _gh_request("GET", f"/gists/{gid}")
            content = data["files"].get(CATALOG_GIST_FILE, {}).get("content", "[]")
            servers = json.loads(content)
        except Exception:
            servers = []
        # Заменить или добавить нашу запись
        servers = [s for s in servers if s.get("server_id") != sid]
        servers.append(entry)
        _gh_request("PATCH", f"/gists/{gid}", {
            "files": {CATALOG_GIST_FILE: {"content": json.dumps(servers, ensure_ascii=False, indent=2)}}
        }, token=token)
        return gid, sid
    else:
        # Создать новый публичный Gist
        data, _ = _gh_request("POST", "/gists", {
            "description": "SteamModTracker server catalog",
            "public": True,
            "files": {CATALOG_GIST_FILE: {"content": json.dumps([entry], ensure_ascii=False, indent=2)}}
        }, token=token)
        return data["id"], sid


def remove_server(gist_id, token, server_id):
    """Убрать запись сервера из каталога при остановке."""
    try:
        data, _ = _gh_request("GET", f"/gists/{gist_id}")
        content = data["files"].get(CATALOG_GIST_FILE, {}).get("content", "[]")
        servers = [s for s in json.loads(content) if s.get("server_id") != server_id]
        _gh_request("PATCH", f"/gists/{gist_id}", {
            "files": {CATALOG_GIST_FILE: {"content": json.dumps(servers, ensure_ascii=False, indent=2)}}
        }, token=token)
    except Exception:
        pass


def best_servers(gist_id=None):
    """
    Получить серверы отсортированные по прогрессу (best_progress).
    Возвращает список: [{server_id, url, name, stats, published_at}]
    """
    servers = get_catalog(gist_id)
    return sorted(servers, key=lambda s: s.get("stats", {}).get("best_progress", 0), reverse=True)
