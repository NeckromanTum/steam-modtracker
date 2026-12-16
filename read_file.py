#!/usr/bin/env python3
"""Скрипт для корректного чтения файла tracker_core.py"""

import os
from pathlib import Path

# Путь к файлу
file_path = "E:\\\\Новая папка (4)\\\\SteamModTracker-github\\\\src\\\\tracker_core.py"

# Попытка 1: чтение с chardet для детектирования кодировки
print("=== Попытка 1: Детектирование и чтение файла ===")

try:
    # Загрузить chardet если не установлен
    import chardet
    
    with open(file_path, "rb") as f:
        content_bytes = f.read(10000)
    
    # Детектировать кодировку
    result = chardet.detect(content_bytes)
    print(f"Детектированная кодировка: {result['encoding']}")
    print(f"Конфиденциальность: {result['confidence']}")
    
    # Чтение с детектированной кодировкой
    with open(file_path, "r", encoding=result['encoding']) as f:
        lines = f.readlines()[:200]
        
        # Очистка строк - удаление нулевых байтов и лишних символов
        cleaned_lines = []
        for line in lines:
            stripped = line.lstrip('\x00')  # Удалить null byte если присутствует
            stripped = stripped.replace('\u00b6', '').replace('\u2013', '—').replace('\u2014', '—')  # Очистка спецсимволов
            cleaned_lines.append(stripped.rstrip())
        
        print(f"\n=== Первые 10 строк файла ({result['encoding']}) ===")
        for i, line in enumerate(cleaned_lines[:10]):
            print(f"{i+1}: {line}")
    
    # Попытка 2: чтение без явного указание кодировки
    print("\n=== Попытка 2: Чтение без явной кодировки ===")
    with open(file_path, "r", encoding='utf-8-sig') as f:  # utf-8-sig обрабатывает BOM
        lines = f.readlines()[:200]
        for i, line in enumerate(lines[:10]):
            print(f"{i+1}: {repr(line[:80])}")
    
except Exception as e:
    print(f"Ошибка: {e}")

# Попытка 3: Чтение как raw bytes для анализа структуры
print("\n=== Попытка 3: Анализ структуры (поиск ключевых слов) ===")
with open(file_path, "rb") as f:
    content = f.read()
    
content_str = content.decode('utf-8', errors='ignore')

# Ищем поля, связанные с версиями
keywords = ['version', 'game_version', 'mod_version', 'compatible', 'steam_app_id']
print("\nНайдены вхождения ключевых слов:")
for keyword in keywords:
    if keyword.lower() in content_str.lower():
        print(f"  '{keyword}': найдено")

# Ищем определения классов ModGame и ModBuild
if 'class' in content_str and 'ModGame' in content_str or 'modgame' in content_str:
    print("\n=== Структура объекта Game/Mod ===")
    # Поиск индексов строк с class
    lines = content_str.split('\n')
    for i, line in enumerate(lines):
        if 'class' in line and ('ModGame' in line or 'modgame' in line or 'ModBuild' in line or 'modbuild' in line):
            print(f"Строка {i+1}: {line.strip()}")
            # Показать следующие несколько строк для понимания структуры
            for j in range(1, 5):
                if i+j < len(lines):
                    print(f"Строка {i+j+1}: {lines[i+j]}")

print("\n=== Готово ===")
