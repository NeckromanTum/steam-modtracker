# SteamModTracker — Полный план развития

## Контекст
Репозиторий: `NeckromanTum/steam-modtracker` (GitHub)
Рабочая копия: `e:\Новая папка (4)\SteamModTracker-github`
Версия: 1.0.0 (MIT © NeckromanTum)

Приложение Windows (Tkinter→PyInstaller EXE) для отслеживания обновлений модов Steam Workshop.
Основная логика вынесена в `src/tracker_core.py` (многопользовательский `Tracker` класс).

---

## Этап 1: Вставка текста со ссылками (в работе)

**Цель:** окно «Добавить сборку или мод» принимает произвольный текст и добавляет все найденные ссылки.

### ✅ Сделано
- `src/tracker_core.py`:
  - `extract_ids(text) -> list[str]` — находит все `?id=`, `/changelog/`, голые 5–12 цифр
  - `Tracker.track_many(chat, ids)` — цикл по `track()`, мягкая обработка ошибок, возвращает (added, skipped, errors)

- `src/mod_tracker_app.pyw`:
  - Диалог `add()` переписан: `tk.Text` (~5 строк) вместо `Entry`
  - Превью: «✓ Найдено N ссылок» под полем (обновляется при вводе, debounce)
  - `Worker.do("add_many")` — `track_many()`, сводка в журнал
  - Ctrl+Enter для подтверждения

- EXE собирается успешно

### 🔨 Осталось
1. Финальная проверка: вставить текст с несколькими ссылками → все добавляются
2. Тест UI: диалог открывается, превью работает, сводка выводится
3. Обновить `CHANGELOG.md`: добавить пункт о вставке нескольких ссылок
4. Git: commit + push (если GitHub готов)

### Как проверить
```powershell
cd "e:\Новая папка (4)\SteamModTracker-github"

# Собрать EXE
.\build\build.ps1

# Или запустить .pyw для ручного теста
python src\mod_tracker_app.pyw --data "%TEMP%\smt_test.json"

# В приложении: кнопка "Добавить", вставить текст со ссылками:
# https://steamcommunity.com/sharedfiles/filedetails/?id=3844920553
# https://steamcommunity.com/sharedfiles/filedetails/?id=1234567
# 2345678
```

---

## Этап 2: Инструментарий для авторов сборок (потом)

**Цель:** автор сборки вручную помечает критические моды.

### План
- Новая вкладка «Автор сборки» в приложении
- Выбрать отслеживаемую сборку → список модов + чекбоксы
- Сохранить в `data["items"][iid]["author_critical"]`
- `Tracker.critical(iid)` учитывает ручные метки поверх RequiredItems/библиотек
- Экспорт разметки (JSON для обмена)

### Файлы
- `src/mod_tracker_app.pyw`: новая вкладка `author_tab()`
- `src/tracker_core.py`: `Tracker.set_critical()`, обновить `critical()`

---

## Этап 3: Серверная оболочка (потом)

**Цель:** любой может поднять хост, пользователи подключаются с авто-токеном.

### План
- `server.py` (HTTP API поверх `Tracker`):
  - `POST /track` — добавить сборку
  - `GET /items` — список сборок пользователя
  - `GET /status/{id}` — статус сборки
  - `POST /check/{id}` — проверить
  - `GET /events` — event stream

- Авторизация:
  - Первое подключение: сервер выдаёт `token` (uuid)
  - Приложение хранит в `%APPDATA%\SteamModTracker\server_token`
  - Сервер хранит `data["tokens"][sha256(token)]` → chat_id

- Приложение:
  - Новая вкладка «Настройки → Сервер» (URL + режим локально/удалённо)
  - `Worker` выбирает: локальный `Tracker` или HTTP вызовы

- Хостинг:
  - `server_config.json`: порт, `data_path`, `max_users`
  - README: «запустите python server.py»
  - SystemD/batch script для 24/7

### Файлы
- `server/server.py` — HTTP server
- `server/server_config.json` — конфиг
- `src/mod_tracker_app.pyw`: вкладка настроек сервера
- `README.md`: раздел «Развёртывание сервера»

---

## Текущее состояние: Этап 1

**Статус:** 90% — диалог переписан, тесты на корневом уровне пройдены, осталось UI-тестирование.

**Команды для продолжения:**
```powershell
cd "e:\Новая папка (4)\SteamModTracker-github"

# 1. Финальный тест
python src\mod_tracker_app.pyw

# 2. Если всё ОК — коммитить
git add -A
git commit -m "Этап 1: вставка текста со ссылками"
git push origin main

# 3. Обновить версию (если нужна новая) и тег для релиза
# git tag v1.0.1 && git push origin v1.0.1
```

**В новом окне:**
- Продолжить тестирование диалога
- Уточнить, нужна ли новая версия и релиз
- Начать Этап 2, если Этап 1 готов
