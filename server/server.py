"""
SteamModTracker — серверная оболочка.

Запуск:
    python server.py [--config server_config.json]

API:
    POST /register              -> {token, chat_id}
    POST /track                 -> {text: "..."} -> {added, skipped, errors}
    GET  /items                 -> список сборок пользователя
    GET  /items/<id>            -> статус конкретной сборки
    POST /check/<id>            -> проверить сборку
    POST /check/all             -> проверить все сборки
    GET  /events                -> последние события журнала
    POST /settings              -> обновить настройки
    GET  /me                    -> информация о пользователе

Авторизация: заголовок Authorization: Bearer <token>
"""
import argparse
import hashlib
import json
import os
import re
import sys
import threading
import time
import uuid
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
import tracker_core as tc

CONFIG_PATH = os.path.join(HERE, "server_config.json")


def sha256(s):
    return hashlib.sha256(s.encode()).hexdigest()


def load_config(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


class Server:
    def __init__(self, cfg):
        self.cfg = cfg
        tc.LOG_PATH = cfg.get("log_path", "server.log")
        self.tracker = tc.Tracker({
            "collection": "",
            "check_time": cfg.get("check_time", "12:00"),
            "version_threshold": float(cfg.get("version_threshold", 0.5)),
            "max_items": int(cfg.get("max_items_per_user", 20)),
        }, cfg.get("data_path", "server_data.json"))
        self._lock = threading.Lock()
        self._catalog_gist = cfg.get("catalog_gist_id", "")
        self._catalog_token = cfg.get("github_token", "")
        self._server_id = cfg.get("server_id", "") or str(uuid.uuid4())
        self._server_url = cfg.get("public_url", "")
        self._server_name = cfg.get("name", "")
        # Сохраняем server_id обратно в конфиг
        cfg["server_id"] = self._server_id
        if "tokens" not in self.tracker.data:
            self.tracker.data["tokens"] = {}
            self.tracker.save()
        t = threading.Thread(target=self._background, daemon=True)
        t.start()
        tc.log("Сервер запущен")

    def _background(self):
        while True:
            time.sleep(60)
            with self._lock:
                try:
                    self.tracker.check_games()
                    self.tracker.deps_step()
                    if self.tracker.daily_due():
                        self.tracker.daily()
                except Exception as e:
                    tc.log(f"Фон: {e}")
            # Публикуем в каталог раз в 5 минут
            self._publish_tick = getattr(self, "_publish_tick", 0) + 1
            if self._publish_tick >= 5 and self._catalog_token and self._server_url:
                self._publish_tick = 0
                try:
                    self._publish_catalog()
                except Exception as e:
                    tc.log(f"Каталог: {e}")

    def _get_stats(self):
        items = self.tracker.data.get("items", {})
        users = len(self.tracker.data.get("tokens", {}))
        best = 0.0
        for it in items.values():
            if it.get("kind") != "collection":
                continue
            g = self.tracker.game(it.get("app")) if it.get("app") else {}
            c = self.tracker.counts(it, g)
            avail = c["ok"] + c["old"] + c["bad"]
            if avail:
                best = max(best, c["ok"] / avail)
        return {"users": users, "items": len(items), "best_progress": round(best, 3)}

    def _publish_catalog(self):
        import sys as _sys, os as _os
        _sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
        import catalog
        stats = self._get_stats()
        gist_id, _sid = catalog.publish_server(
            url=self._server_url,
            token=self._catalog_token,
            gist_id=self._catalog_gist or None,
            name=self._server_name,
            stats=stats,
            server_id=self._server_id,
        )
        if not self._catalog_gist:
            self._catalog_gist = gist_id
            self.cfg["catalog_gist_id"] = gist_id
            tc.log(f"Создан каталог Gist: https://gist.github.com/{gist_id}")
        tc.log(f"Каталог обновлён: прогресс={stats['best_progress']:.0%}")

    # --- Авторизация ---

    def register(self, device="unknown"):
        """Зарегистрировать нового пользователя, вернуть токен."""
        max_users = int(self.cfg.get("max_users", 50))
        if len(self.tracker.data.get("tokens", {})) >= max_users:
            return None, "Сервер заполнен (достигнут лимит пользователей)"
        token = str(uuid.uuid4())
        h = sha256(token)
        # chat_id = следующий свободный номер
        used = {v["chat_id"] for v in self.tracker.data["tokens"].values()}
        chat_id = max(used, default=0) + 1
        self.tracker.data.setdefault("tokens", {})[h] = {
            "chat_id": chat_id,
            "device": device[:64],
            "created": time.time(),
            "last_seen": time.time(),
        }
        self.tracker.register(chat_id)
        self.tracker.save()
        tc.log(f"Новый пользователь: chat_id={chat_id} device={device}")
        return {"token": token, "chat_id": chat_id}, None

    def auth(self, token):
        """Вернуть chat_id по токену или None."""
        if not token:
            return None
        h = sha256(token)
        entry = self.tracker.data.get("tokens", {}).get(h)
        if not entry:
            return None
        entry["last_seen"] = time.time()
        return entry["chat_id"]

    def me(self, chat_id):
        entry = next((v for v in self.tracker.data["tokens"].values() if v["chat_id"] == chat_id), {})
        return {
            "chat_id": chat_id,
            "device": entry.get("device"),
            "created": entry.get("created"),
            "last_seen": entry.get("last_seen"),
            "items": len(self.tracker.data["users"].get(str(chat_id), {}).get("items", [])),
        }

    # --- API методы ---

    def api_track(self, chat_id, text):
        ids = tc.extract_ids(text or "")
        if not ids:
            return {"error": "Не найдено ссылок на Steam Workshop"}, 400
        added, skipped, errors = self.tracker.track_many(chat_id, ids)
        return {
            "added": added,
            "skipped": skipped,
            "errors": [{"id": iid, "error": err} for iid, err in errors],
        }, 200

    def api_items(self, chat_id):
        u = self.tracker.data["users"].get(str(chat_id), {})
        result = []
        for iid in u.get("items", []):
            if iid not in self.tracker.data["items"]:
                continue
            it = self.tracker.ensure_info(iid)
            g = self.tracker.game(it.get("app"))
            c = self.tracker.counts(it, g)
            result.append({
                "id": iid,
                "title": it.get("title", iid),
                "kind": it.get("kind"),
                "game": tc.release_label(g),
                "version": tc.version_name(g),
                "counts": c,
                "ready": self.tracker.ready(c),
                "last_check": it.get("last_check"),
            })
        return result, 200

    def api_item_status(self, chat_id, iid):
        u = self.tracker.data["users"].get(str(chat_id), {})
        if iid not in u.get("items", []):
            return {"error": "Не найдено"}, 404
        text = self.tracker.status_text(iid)
        return {"id": iid, "status": re.sub(r"<[^>]+>", "", text)}, 200

    def api_check(self, chat_id, iid):
        u = self.tracker.data["users"].get(str(chat_id), {})
        if iid not in u.get("items", []):
            return {"error": "Не найдено"}, 404
        report, msgs = self.tracker.check_item(iid)
        self.tracker.save()
        return {"report": re.sub(r"<[^>]+>", "", report), "messages": len(msgs)}, 200

    def api_check_all(self, chat_id):
        u = self.tracker.data["users"].get(str(chat_id), {})
        items = u.get("items", [])
        results = []
        for iid in items:
            try:
                report, msgs = self.tracker.check_item(iid)
                results.append({"id": iid, "ok": True, "messages": len(msgs)})
            except Exception as e:
                results.append({"id": iid, "ok": False, "error": str(e)})
        self.tracker.save()
        return {"checked": len(results), "results": results}, 200

    def api_events(self, chat_id, limit=50):
        events = self.tracker.data.get("app_events", [])[-limit:]
        return {"events": events}, 200

    def api_settings(self, chat_id, body):
        allowed = {"version_threshold", "check_time", "notify"}
        for k, v in body.items():
            if k not in allowed:
                continue
            if k == "version_threshold":
                self.tracker.cfg["version_threshold"] = float(v)
            elif k == "check_time":
                if re.fullmatch(r"\d{1,2}:\d{2}", str(v)):
                    self.tracker.data["check_time"] = v
        self.tracker.save()
        return {"ok": True}, 200


# --- HTTP Handler ---

class Handler(BaseHTTPRequestHandler):
    server_instance: "Server" = None

    def log_message(self, format, *args):
        pass  # подавляем стандартный лог

    def send_json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", len(body))
        self.end_headers()
        self.wfile.write(body)

    def read_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode())
        except Exception:
            return {}

    def get_token(self):
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            return auth[7:].strip()
        return None

    def route(self, method):
        srv = self.server_instance
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/")
        parts = [p for p in path.split("/") if p]

        # GET /catalog — публичный, без авторизации
        if method == "GET" and parts == ["catalog"]:
            with srv._lock:
                stats = srv._get_stats()
            return self.send_json({
                "server_id": srv._server_id,
                "name": srv._server_name or srv._server_url,
                "version": "1.1.0",
                "stats": stats,
            })

        # POST /register — без авторизации
        if method == "POST" and parts == ["register"]:
            body = self.read_body()
            with srv._lock:
                result, err = srv.register(body.get("device", "unknown"))
            if err:
                return self.send_json({"error": err}, 503)
            return self.send_json(result)

        # Всё остальное — с авторизацией
        token = self.get_token()
        with srv._lock:
            chat_id = srv.auth(token)
        if not chat_id:
            return self.send_json({"error": "Unauthorized"}, 401)

        with srv._lock:
            if method == "GET" and parts == ["me"]:
                return self.send_json(srv.me(chat_id))
            if method == "POST" and parts == ["track"]:
                body = self.read_body()
                data, code = srv.api_track(chat_id, body.get("text", ""))
                return self.send_json(data, code)
            if method == "GET" and parts == ["items"]:
                data, code = srv.api_items(chat_id)
                return self.send_json(data, code)
            if method == "GET" and len(parts) == 2 and parts[0] == "items":
                data, code = srv.api_item_status(chat_id, parts[1])
                return self.send_json(data, code)
            if method == "POST" and len(parts) == 2 and parts[0] == "check" and parts[1] == "all":
                data, code = srv.api_check_all(chat_id)
                return self.send_json(data, code)
            if method == "POST" and len(parts) == 2 and parts[0] == "check":
                data, code = srv.api_check(chat_id, parts[1])
                return self.send_json(data, code)
            if method == "GET" and parts == ["events"]:
                data, code = srv.api_events(chat_id)
                return self.send_json(data, code)
            if method == "GET" and parts == ["catalog"]:
                # Публичный — без авторизации
                pass  # обработан выше
            if method == "POST" and parts == ["settings"]:
                body = self.read_body()
                data, code = srv.api_settings(chat_id, body)
                return self.send_json(data, code)

        self.send_json({"error": "Not found"}, 404)

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")


def make_handler(srv_instance):
    class H(Handler):
        server_instance = srv_instance
    return H


def main():
    parser = argparse.ArgumentParser(description="SteamModTracker Server")
    parser.add_argument("--config", default=CONFIG_PATH)
    args = parser.parse_args()

    cfg = load_config(args.config)
    os.chdir(os.path.dirname(os.path.abspath(args.config)))

    srv = Server(cfg)
    host, port = cfg.get("host", "0.0.0.0"), int(cfg.get("port", 8080))
    httpd = HTTPServer((host, port), make_handler(srv))
    tc.log(f"HTTP сервер: http://{host}:{port}")
    print(f"SteamModTracker Server запущен: http://{host}:{port}")
    print("Ctrl+C для остановки")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    tc.log("Сервер остановлен")


if __name__ == "__main__":
    main()
