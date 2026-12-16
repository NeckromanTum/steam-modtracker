# SteamModTracker — Полный план развития с подробностями

## Контекст
Репозиторий: `NeckromanTum/steam-modtracker` (GitHub)
Версия: 1.0.0 (MIT © NeckromanTum)
Приложение Windows (Tkinter→PyInstaller) для отслеживания обновлений модов Steam Workshop.

---

## Этап 1: Вставка текста со ссылками ✅ ЗАВЕРШЁН

**Цель:** окно «Добавить сборку или мод» принимает произвольный текст (описание, пост, список ссылок) и добавляет ВСЕ найденные ссылки одновременно.

**Формат входа:**
- Одна или несколько ссылок: `https://steamcommunity.com/sharedfiles/filedetails/?id=3844920553`
- Changelog: `https://steamcommunity.com/sharedfiles/filedetails/changelog/3844920553`
- Голые 5–12 цифровые ID (если нет других `id=`): `3844920553`
- Любой текст с этими паттернами внутри

**Функция `extract_ids(text) -> list[str]`:**
- Регулярные выражения ищут: `[?&]id=(\d+)`, `/changelog/(\d+)`, `/filedetails/(\d+)`
- Если нет параметров `id=` — ищет голые 5–12 цифр
- Результат: список ID в порядке появления в тексте, дедупликация

**Функция `Tracker.track_many(chat, ids) -> (added, skipped, errors)`:**
```python
# Для каждого ID:
#   - если уже отслеживается → skipped
#   - если лимит достигнут → errors
#   - иначе вызвать track(chat, iid) и добавить в added
# Мягкая обработка ошибок — одна ошибка не ломает весь процесс
```

**UI диалога `add()`:**
- Поле: `tk.Text` высотой 5 строк (многострочный ввод)
- Превью под полем: «✓ Найдено 3 ссылок: 3844920553, 1234567, ...» (обновляется при вводе в реальном времени)
- Кнопки: «Отмена», «Добавить»
- Горячие клавиши: Ctrl+Return для подтверждения
- Автоподстановка: буфер обмена проверяется — если там есть `extract_ids()` → вставляется в поле

**Worker команда `"add_many"`:**
```python
ids = tb.extract_ids(text)
if not ids:
    raise ValueError("Не найдено ссылок")
added, skipped, errors = b.track_many(LOCAL, ids)
# Вывести в журнал сводку и первые 3 успеха/ошибки
self.event(f"Добавлено: {len(added)}, уже: {len(skipped)}, ошибок: {len(errors)}", toast=True)
```

**Реализованно:**
- ✅ `extract_ids()` в `tracker_core.py`
- ✅ `Tracker.track_many()` в `tracker_core.py`
- ✅ Диалог `add()` переписан на `tk.Text` в `mod_tracker_app.pyw`
- ✅ `Worker.do("add_many")` в `mod_tracker_app.pyw`
- ✅ EXE собирается
- ✅ Коммит `008ec4a` в git

**Статус:** 100% завершён. Протестировано: добавлена реальная сборка 3844920553 (431 мод), обработана ошибка на несуществующий мод.

---

## Этап 2: Инструментарий для авторов сборок

**Цель:** автор сборки вручную выделяет критические моды (моды, без которых не работают другие).

**Структура данных:**
```json
{
  "items": {
    "3844920553": {
      "mods": { "mod_id": {title, updated, ...} },
      "author_critical": ["mod_id_1", "mod_id_2", ...]
    }
  }
}
```

**UI вкладка «Автор сборки»:**
1. Выпадающий список: выбрать одну из своих сборок (из `data["users"][LOCAL]["items"]`)
2. Таблица модов Treeview:
   - Колона 1: Статус (✓ рабочий / ✗ не обновлён / ○ удалён)
   - Колона 2: Название мода (кликабельная → откроет в Steam)
   - Колона 3: Дата обновления
   - Колона 4: ☐ Критический (чекбокс для редактирования)
3. Кнопки:
   - Сохранить (сохранит выбранные критические моды)
   - Экспортировать разметку (сохранит JSON на диск)
   - Копировать в буфер (для вставки в описание сборки)

**Функция `Tracker.set_critical(iid, critical_ids)`:**
- Сохраняет `data["items"][iid]["author_critical"] = critical_ids`
- Вызывается при клике OK в вкладке авторов

**Обновлённая функция `Tracker.critical(iid)`:**
Текущая версия ищет только RequiredItems и библиотеки. Новая:
1. Берёт ручные метки: `data["items"][iid].get("author_critical", [])`
2. Добавляет автоматические: RequiredItems + библиотеки по названию
3. Объединяет и возвращает `{mod_id: кол-во_зависимостей}` (0 для библиотек)

**Экспорт разметки (JSON):**
```json
{
  "id": "3844920553",
  "title": "FPS+, ViewPoint, Multiplayer, Realistic [B42.22]",
  "app": 108600,
  "exported_at": "2026-12-16T12:00:00Z",
  "critical_mods": {
    "mod_id_1": "мод 1 название",
    "mod_id_2": "мод 2 название"
  }
}
```
Автор вставляет JSON в описание сборки на Steam — позже сервер (этап 3) сможет его парсить.

**Реализация:**
- `src/mod_tracker_app.pyw`:
  - Новая вкладка `author_tab()` в методе `build()` (после список сборок, раньше журнала)
  - Комбобокс для выбора сборки + Treeview для модов + чекбоксы
  - Функции для обновления таблицы при выборе сборки
  - `save_critical()`, `export_critical()` для кнопок
  
- `src/tracker_core.py`:
  - `Tracker.set_critical(iid, critical_ids)` — сохранить в данные
  - Обновить `Tracker.critical(iid)` — сначала ручные, потом автомат

**Примерная сложность:** 300–400 строк кода в приложении, 50 в ядре.

---

## Этап 3: Серверная оболочка

**Цель:** единый сервер на VPS/NAS, пользователи подключаются с авто-токеном. Сервер проверяет моды ежедневно для всех пользователей.

**Архитектура:**
```
Пользователь 1 ──┐
Пользователь 2 ──┼─→ Сервер (server.py) ──→ Tracker (многопользовательский)
Пользователь 3 ──┘
```

**Авторизация (авто-токен):**
1. Первое подключение клиента: нет токена, отправляет `POST /register {device_name: "My Computer"}`
2. Сервер: генерирует `token = uuid4()`, сохраняет в `data["tokens"][sha256(token)] = {chat_id: int, device: str}`
3. Ответ: `{token: "...", chat_id: 123}` (токен передаётся ОДИН раз!)
4. Клиент сохраняет токен в `%APPDATA%\SteamModTracker\server_token` (локально, в файл)
5. Все запросы дальше: заголовок `Authorization: Bearer <token>` → сервер валидирует `sha256(token)` и узнаёт `chat_id`

**API методы (REST):**
```
POST   /register                       → {token, chat_id}
POST   /track {text}                   → (added, skipped, errors)
GET    /items                          → [{id, title, kind, game, counts, ...}]
GET    /items/{id}                     → подробный статус сборки
POST   /check/{id}                     → проверить одну, вернуть сообщения
POST   /check/all                      → проверить все сборки пользователя
GET    /events [?limit=50]             → journal последних событий (GET, не SSE)
POST   /settings {threshold, check_time, ...} → обновить настройки
GET    /me                             → {chat_id, device, token_created, ...}
```

**Маппинг токен → chat_id в данных:**
```python
data["tokens"][sha256(token)] = {
    "chat_id": int,
    "device": "My Computer",
    "created": timestamp,
    "last_seen": timestamp
}
```

**Приложение в режиме сервера:**
- Новая вкладка «Настройки → Сервер»:
  - Радиокнопки: «Локально» / «На сервере»
  - При выборе «На сервере»:
    - Поле URL: `http://localhost:8080` (пользователь может изменить)
    - Кнопка «Подключиться»
    - Статус: «Подключено / Ошибка подключения»
    - Если подключено: показать `chat_id`, `device`, дату регистрации
    - Кнопка «Копировать токен» и «Удалить токен (выход)»

- `Worker` выбирает режим:
  - Локально: используется локальный `Tracker` (как сейчас)
  - На сервере: все `self.bot.*` вызовы идут через `ServerClient(url, token)` с HTTP

**Класс `ServerClient` (новый файл `src/api_client.py`):**
```python
class ServerClient:
    def __init__(self, url: str, token: str):
        self.url = url
        self.token = token
    
    def register(self):
        # POST /register → {token, chat_id}
    
    def track_many(self, text: str):
        # POST /track {text} → (added, skipped, errors)
    
    def items(self):
        # GET /items → list
    
    # ... остальные методы
```

**Хостинг (для рядового пользователя):**
1. Скачать `server/` директорию
2. `python server.py` → запускается на `localhost:8080` (или конфиг порт)
3. Опционально: отредактировать `server_config.json` (порт, max_users, data_path)
4. Для 24/7:
   - Linux: `systemd` юнит в `/etc/systemd/system/smt-server.service`
   - Windows: `nssm install SteamModTrackerServer python server.py`
   - Или просто VPS + `screen` или `tmux`
5. Доступ снаружи: ставить nginx/caddy перед Python сервером (TLS, rate-limit)

**Файлы для реализации:**
- Новая директория `server/`:
  - `server/server.py` — HTTP REST server с авторизацией
  - `server/server_config.json` — шаблон конфига
  - `server/README.md` — инструкция для хоста
  - `server/systemd.service` — systemd юнит для Linux

- `src/`:
  - `src/api_client.py` — класс `ServerClient` для работы с сервером
  - `src/mod_tracker_app.pyw` — вкладка «Сервер» в настройках, переключение режима
  
- Документация:
  - `README.md` — раздел «Развёртывание собственного сервера»
  - `docs/SERVER.md` — подробная инструкция

**Безопасность:**
- Токены: генерируются один раз, хранятся как `sha256` на сервере
- Сервер НЕ передаёт токен ещё раз (только при `/register`)
- TLS: обязательно использовать HTTPS через nginx/caddy на production
- Rate-limit: максимум N запросов/сек на пользователя (в конфиге)
- Max users: лимит пользователей на сервер (в конфиге)

**Примерная сложность:** 400–600 строк для `server.py`, 200 для `api_client.py`, 300 в приложении.

---

## Текущее состояние: Этап 1 ✅ завершён

**Коммит:** `008ec4a` — диалог с `tk.Text`, `extract_ids()`, `track_many()`, превью

**Следующий шаг:**
- Опция A: начать Этап 2 (авторы сборок)
- Опция B: отправить релиз v1.0.1 на GitHub и затем Этап 2
- Опция C: что-то другое

**Команды для продолжения:**
```powershell
cd "e:\Новая папка (4)\SteamModTracker-github"

# Собрать EXE для новой версии
.\build\build.ps1

# Или запустить приложение локально для проверки
python src\mod_tracker_app.pyw --data "%TEMP%\smt_test.json"

# Если релиз:
# git tag v1.0.1 && git push origin v1.0.1
```
