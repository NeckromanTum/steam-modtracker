const fs = require('fs');
const readline = require('readline');

// Загрузка данных из файлов
function loadData(filePath) {
    const content = fs.readFileSync(filePath, 'utf-8');
    // Парсим JSON с поддержкой кавычек в строках (для версий с апострофами)
    return JSON.parse(content);
}

const gamesData = loadData('sources/games.json');
const itemsData = loadData('sources/items.json');

// Вспомогательная функция для форматирования версии
function formatVersion(versionStr) {
    if (!versionStr) return 'Нет версии';
    // Заменяем кавычки на апострофы для красивого вывода
    return versionStr.replace(/'/g, "′").trim();
}

// Вспомогательная функция для форматирования даты
function formatDate(dateStr) {
    if (!dateStr) return '-';
    const date = new Date(dateStr);
    return date.toLocaleDateString('ru-RU');
}

// Создание таблицы совместимости
function createCompatibilityTable() {
    console.log('\n====================================');
    console.log('       ФИЛЬТРАЦИЯ ИГР И МОДОВ       ');
    console.log('====================================\n');

    // Таблица игр и версий
    console.log('┌──────────────────────────────────────────────┐');
    console.log('│           СПИСОК ИГР И ВЕРСИЙ                │');
    console.log('├──────────────────────────────────────────────┤');

    gamesData.forEach((game, index) => {
        const platforms = game.platforms.length > 0 
            ? game.platforms.join(', ') 
            : 'Не указано';
        
        console.log(`│ ${index + 1}. ${formatVersion(game.title.padEnd(25))} [${formatDate(game.version)}] │`);
        console.log(`│   Платформы: ${platforms.padEnd(20)} │`);
    });
    console.log('└──────────────────────────────────────────────┘');

    // Таблица совместимости модов и сборок
    console.log('\n┌─────────────────────────────────────────────────────────────────┐');
    console.log('│              СПИСОК МОДОВ И СБОРОК                                │');
    console.log('├─────────────────────────────────────────────────────────────────┤');
    console.log(`│ ${String(0).padStart(18)} ${String('ID').padEnd(24)}  Игра       | Совместимость        │`);
    console.log('├─────────────────────────────────────────────────────────────────┤');

    const items = itemsData.items;
    let itemIndex = 0;

    items.forEach(item => {
        if (item.type === 'mod' || item.type === 'build') {
            const compatibleGames = [];
            
            // Находим игры, с которыми мод/сборка совместима
            gamesData.forEach(game => {
                let isCompatible = false;
                
                // Если version_game = null - полная совместимость
                if (item.version_game === null) {
                    isCompatible = true;
                } else if (game.version === item.version_game) {
                    isCompatible = true;
                }

                if (isCompatible) {
                    compatibleGames.push(game.title);
                }
            });

            const versionDisplay = formatVersion(item.name).padEnd(25);
            
            let compatibilityStr = '';
            if (compatibleGames.length === 0) {
                compatibilityStr = 'Нет';
            } else if (compatibleGames.length === gamesData.length) {
                compatibilityStr = 'Всё игры';
            } else {
                // Показываем совместимые версии для краткости
                const gameVersions = compatibleGames.map(g => g.substring(0, 3));
                compatibilityStr = gameVersions.join(', ') + ' ...';
                if (compatibleGames.length > 10) {
                    compatibilityStr += ` (${compatibleGames.length})`;
                }
            }

            console.log(`│ ${String(itemIndex).padStart(18)} ${String(item.id).padEnd(24)} ${versionDisplay.padEnd(30)} | ${compatibilityStr} │`);
            
            itemIndex++;
        }
    });
    
    const totalItems = items.filter(i => i.type === 'mod' || i.type === 'build').length;
    console.log(`└─────────────────────────────────────────────────────────────────┘ (${totalItems} записей)`);

    // Детальная проверка совместимости
    console.log('\n┌─────────────────────────────────────────────────────────────────┐');
    console.log('│          ДЕТАЛЬНОЕ ПРОВЕРКА СОВМЕСТИМОСТИ                         │');
    console.log('├─────────────────────────────────────────────────────────────────┤');

    // Проверка для каждой игры
    gamesData.forEach((game, gIndex) => {
        console.log(`\n┌─────────────────────────────────────────────────────────────────┐`);
        console.log(`│ ИГРА: ${game.title.padEnd(25)} (версия: ${formatVersion(game.version)}) │`);
        console.log('├─────────────────────────────────────────────────────────────────┤');

        const compatibleItemIndices = [];

        items.forEach((item, iIndex) => {
            if (item.type === 'mod' || item.type === 'build') {
                let isCompatible = false;

                // Проверка совместимости
                if (item.version_game === null) {
                    isCompatible = true;
                } else if (game.version === item.version_game) {
                    isCompatible = true;
                }

                if (isCompatible) {
                    compatibleItemIndices.push(iIndex);
                }
            }
        });

        // Вывод совместимых модов и сборок
        if (compatibleItemIndices.length === 0) {
            console.log('└─────────────────────────────────────────────────────────────────┘');
            console.log(`   ⚠️  Не найдено совместимых модов или сборок`);
        } else {
            console.log(`   compatible: ${compatibleItemIndices.length} записей`);

            compatibleItemIndices.forEach(iIndex => {
                const item = items[iIndex];
                if (item.type === 'mod' || item.type === 'build') {
                    const typeStr = item.type === 'mod' ? 'MOD' : 'BUILD';
                    console.log(`   • ${String(itemIndex).padEnd(14)} | ${String(item.id).padEnd(8)} ${typeStr.padEnd(6)}: ${formatVersion(item.name)}`);
                }
            });

            // Поиск несоответствующих версий (ошибки совместимости)
            const versionMismatches = [];
            items.forEach(item => {
                if ((item.type === 'mod' || item.type === 'build') && item.version_game !== null) {
                    const matchedGame = gamesData.find(g => g.version === item.version_game);
                    if (!matchedGame) {
                        versionMismatches.push({
                            mod: item,
                            missingGameTitle: formatVersion(item.version_game.padEnd(25))
                        });
                    }
                }
            });

            if (versionMismatches.length > 0) {
                console.log(`   ⚠️  Найденные несоответствия:`);
                versionMismatches.forEach(m => {
                    console.log(`      МОД ${formatVersion(m.mod.name.padEnd(15))} ссылается на несуществующую игру: ${m.missingGameTitle}`);
                });
            }
        }

        console.log('└─────────────────────────────────────────────────────────────────┘');
    });

    // Вывод статистики
    console.log('\n====================================');
    console.log('              СТАТИСТИКА             ');
    console.log('====================================');

    const totalGames = gamesData.length;
    const totalItems = items.filter(i => i.type === 'mod' || i.type === 'build').length;
    const nullCompatibilityItems = items.filter(i => 
        (i.type === 'mod' || i.type === 'build') && i.version_game === null
    ).length;

    console.log(`Игры: ${totalGames}`);
    console.log(`Моды и сборки: ${totalItems}`);
    console.log(`Объекты с полной совместимостью (null): ${nullCompatibilityItems}`);
    
    const specificVersionItems = totalItems - nullCompatibilityItems;
    console.log(`Объекты с конкретной версией игры: ${specificVersionItems}`);

    console.log('\n====================================');
    console.log('          Готово!                    ');
    console.log('====================================\n');
}

// Запуск проверки
createCompatibilityTable();
