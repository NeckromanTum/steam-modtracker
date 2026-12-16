import os
import json

# Проверка путей и работы с файлами
repo_path = r'E:\Новая папка (4)\SteamModTracker-github'
sources_path = os.path.join(repo_path, 'sources')

print(f"Проверяю путь: {sources_path}")
print(f"Путь существует: {os.path.exists(sources_path)}")

# Получаем все файлы в sources папке через os.listdir с правильным кодированием
try:
    files = os.listdir(sources_path)
    print(f"\nФайлы в sources:")
    for f in files:
        print(f"  {f}")
except Exception as e:
    print(f"Ошибка при чтении директории: {e}")

# Проверяем games.json
games_json_path = os.path.join(repo_path, 'sources', 'games.json')
if os.path.exists(games_json_path):
    try:
        with open(games_json_path, 'r', encoding='utf-8') as f:
            games_data = json.load(f)
        print(f"\ngames.json загружен. Количество игр: {len(games_data)}")
        
        # Проверяем структуру - есть ли поле version
        if len(games_data) > 0:
            first_game = games_data[0]
            print(f"Первая игра: {first_game}")
            if 'version' in first_game:
                print(f"Игра '{first_game['name']}' имеет версию: {first_game.get('version')}")
    except Exception as e:
        print(f"Ошибка при чтении games.json: {e}")
else:
    print(f"games.json не найден в {games_json_path}")

# Проверяем items.json
items_json_path = os.path.join(repo_path, 'sources', 'items.json')
if os.path.exists(items_json_path):
    try:
        with open(items_json_path, 'r', encoding='utf-8') as f:
            items_data = json.load(f)
        print(f"\nitems.json загружен. Количество записей: {len(items_data)}")
        
        # Проверяем структуру - есть ли поле version
        if len(items_data) > 0:
            first_item = items_data[0]
            print(f"Первый объект: {first_item}")
            if 'version' in first_item:
                print(f"Объект имеет версию: {first_item['version']}")
    except Exception as e:
        print(f"Ошибка при чтении items.json: {e}")
else:
    print(f"items.json не найден в {items_json_path}")

print("\nПроверка завершена!")
