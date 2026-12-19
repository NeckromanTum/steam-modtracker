"""
HTTP-клиент для подключения приложения к серверу SteamModTracker.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

TOKEN_FILE = os.path.join(os.environ.get("APPDATA", ""), "SteamModTracker", "server_token.json")


class ServerClient:
    def __init__(self, url: str, token: str = None):
        self.url = url.rstrip("/")
        self.token = token

    def _req(self, method, path, body=None, timeout=20):
        url = f"{self.url}/{path.lstrip('/')}"
        data = json.dumps(body).encode() if body is not None else None
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode()), r.status
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode()).get("error", str(e))
            except Exception:
                detail = str(e)
            raise RuntimeError(f"HTTP {e.code}: {detail}") from None
        except Exception as e:
            raise RuntimeError(f"Ошибка соединения с сервером: {e}") from None

    def register(self, device="SteamModTracker App"):
        """Первое подключение: получить токен."""
        result, _ = self._req("POST", "/register", {"device": device})
        self.token = result["token"]
        return result

    def me(self):
        result, _ = self._req("GET", "/me")
        return result

    def track(self, text: str):
        result, _ = self._req("POST", "/track", {"text": text})
        return result

    def items(self):
        result, _ = self._req("GET", "/items")
        return result

    def item_status(self, iid: str):
        result, _ = self._req("GET", f"/items/{iid}")
        return result

    def check(self, iid: str):
        result, _ = self._req("POST", f"/check/{iid}")
        return result

    def check_all(self):
        result, _ = self._req("POST", "/check/all")
        return result

    def events(self, limit=50):
        result, _ = self._req("GET", f"/events?limit={limit}")
        return result

    def settings(self, **kwargs):
        result, _ = self._req("POST", "/settings", kwargs)
        return result

    def ping(self):
        """Проверить доступность сервера (не требует авторизации)."""
        try:
            self._req("POST", "/register", {"device": "__ping__"})
            return True
        except RuntimeError as e:
            # 503 = сервер заполнен, но работает
            if "503" in str(e) or "401" in str(e):
                return True
            return False

    # --- Хранение токена на диске ---

    @staticmethod
    def load_saved():
        """Загрузить сохранённое подключение. Вернуть ServerClient или None."""
        try:
            with open(TOKEN_FILE, encoding="utf-8") as f:
                d = json.load(f)
            return ServerClient(d["url"], d["token"])
        except Exception:
            return None

    def save(self, chat_id=None):
        """Сохранить подключение в файл."""
        os.makedirs(os.path.dirname(TOKEN_FILE), exist_ok=True)
        with open(TOKEN_FILE, "w", encoding="utf-8") as f:
            json.dump({"url": self.url, "token": self.token, "chat_id": chat_id}, f)

    @staticmethod
    def clear_saved():
        """Удалить сохранённый токен (выход)."""
        try:
            os.remove(TOKEN_FILE)
        except FileNotFoundError:
            pass
