import json
import flet as ft
from pathlib import Path

# Загружаем данные из источников
def load_data():
    with open("sources/items.json", "r") as f:
        items = json.load(f)
    
    with open("games.json", "r") as f:
        games = json.load(f)
    
    return items, games

# Функция проверки совместимости версий
def check_version_compatibility(item, game_version):
    """
    Проверяет совместимость версии с игрой.
    NULL в version означает полную совместимость (не требуется версия игры).
    """
    item_version = item.get("version")
    if item_version is None:
        return True  # Полная совместимость
    
    version_game = item.get("version_game")
    if version_game and version_game != game_version:
        return False  # Версия не совпадает
    
    return True

# Функция получения версии из JSON строки
def get_version_string(version):
    """Преобразует числовую версию в строку для отображения"""
    return str(int(version))


class VersionFilterApp(ft.App):
    def __init__(self):
        self.items, self.games = load_data()
        self.selected_game = None
        self.filtered_items = []
        
        # UI Container
        self.main_container = ft.Column(
            controls=[],
            horizontal_alignment=ft.ALIGN_START,
            scroll=ft.SCROLL_ALWAYS,
        )
        
        # Header Section
        header = ft.Row(
            controls=[
                ft.Text(
                    text="Steam Mod Tracker - Version Filter Visualizer",
                    size=ft.FONT_LARGE,
                    weight=ft.WIGHT_BOLD,
                    width=ft.FIXED_WIDTH,
                    align=ft.ALIGN_START,
                ),
            ],
            alignment=ft.ALIGN_CENTER,
        )
        
        # Game Selection Section
        game_buttons_container = ft.Column(
            controls=[],
        )
        
        # Filter Controls (checkboxes)
        filter_controls = ft.Column(
            controls=[],
        )
        
        # Main Display Area - will show games, mods, and builds based on filters
        display_area = ft.Column(
            controls=[],
        )
        
        # Footer Section
        footer = ft.Row(
            controls=[
                ft.Text(text="Выбранная игра: "),
                ft.Text(text="Верхняя граница фильтров: "),
                ft.Text(text="Статус фильтрации: "),
            ],
            alignment=ft.ALIGN_CENTER,
            horizontal_alignment=ft.HORIZ_ALIGN_START,
        )

    def build_game_button(self, game):
        """Создаёт кнопку для выбора игры"""
        return ft.ElevatedButton(
            text=f"{game['name']} (v{get_version_string(game['version'])})",
            on_click=self.on_game_selected,
            data=game,
        )

    def build_item_card(self, item):
        """Создаёт карточку для модификации или сборки"""
        name = item.get("name", "Unknown")[:40]
        version = get_version_string(item.get("version"))
        version_game = item.get("version_game") or "None"
        
        card = ft.Card(
            controls=[
                ft.Row(
                    controls=[
                        ft.Text(f"\n{name}", size=ft.FONT_MEDIUM, weight=ft.WIGHT_BOLD),
                    ],
                    alignment=ft.ALIGN_CENTER,
                ),
                ft.Row(
                    controls=[
                        ft.Text(f"Версия: {version}"),
                        ft.Text(text=" ", width=ft.FIT_FILL,),
                        ft.Text(f"{version_game}"),
                        ft.Text(text=" "),
                        ft.Switch(
                            checked=self.is_compatible(item, self.selected_game),
                            active_color=ft.colors.BLUE,
                            on_tap=self.on_item_checked,
                            data=item,
                        ),
                    ],
                ),
            ],
        )
        
        return card

    def is_compatible(self, item, game):
        """Проверяет совместимость"""
        if self.selected_game is None:
            return False
        return check_version_compatibility(item, self.selected_game['version'])

    def on_item_checked(self, event):
        """Обработчик клика по переключателю модификации/сборки"""
        item_data = event.control.data
        
        # Обновить состояние и перерисовать фильтры
        if event.control.checked:
            self.filtered_items.append(item_data)
        else:
            if item_data in self.filtered_items:
                self.filtered_items.remove(item_data)
        
        self.update_filtered_checks()

    def update_filtered_checks(self):
        """Обновляет список выбранных модификаций/сборок"""
        cards = []
        for item in self.filtered_items:
            card = self.build_item_card(item)
            cards.append(card)
        
        display_area.controls = cards

    def on_game_selected(self, event):
        """Обработчик выбора игры"""
        game_data = event.control.data
        
        self.selected_game = game_data
        self.display_title()
        self.display_games(game_data)
        self.apply_filters(game_data)
        self.update_filtered_checks()
        
        footer.controls[1].controls[0].value = get_version_string(self.selected_game['version'])

    def apply_filters(self, game):
        """Применяет фильтры к модификациям и сборкам"""
        compat_items = []
        for item in self.items:
            if check_version_compatibility(item, game['version']):
                compat_items.append(item)
        
        self.filtered_items = compat_items

    def display_title(self):
        """Отображает заголовок приложения"""
        title = ft.Text(
            text="Steam Mod Tracker - Version Filter Visualizer",
            size=ft.FONT_LARGE,
            weight=ft.WIGHT_BOLD,
            align=ft.ALIGN_START,
            width=ft.FIT_FILL,
        )
        self.main_container.controls[0].controls.clear()
        self.main_container.controls[0].controls.append(title)

    def display_games(self, selected_game):
        """Отображает список выбранных игр"""
        buttons = []
        
        for game in self.games:
            button = self.build_game_button(game)
            buttons.append(button)
        
        game_buttons_container.controls = buttons

    def update_filtered_checks(self):
        """Обновляет переключатели совместимости"""
        for item in self.items:
            checkbox = ft.Switch(
                checked=self.is_compatible(item, self.selected_game),
                active_color=ft.colors.BLUE,
                on_tap=self.on_item_checked,
                data=item,
            )
            filter_controls.controls.append(checkbox)

    def apply_filters(self, game):
        """Применяет фильтры к модификациям и сборкам"""
        compat_items = []
        for item in self.items:
            if check_version_compatibility(item, game['version']):
                compat_items.append(item)
        
        self.filtered_items = compat_items

    def display_header(self):
        """Отображает заголовок"""
        title = ft.Text(
            text="Steam Mod Tracker - Version Filter Visualizer",
            size=ft.FONT_LARGE,
            weight=ft.WIGHT_BOLD,
            align=ft.ALIGN_START,
            width=ft.FIT_FILL,
        )
        self.main_container.controls[0].controls.clear()
        self.main_container.controls[0].controls.append(title)

    def display_games(self, selected_game):
        """Отображает список выбранных игр"""
        buttons = []
        
        for game in self.games:
            button = self.build_game_button(game)
            buttons.append(button)
        
        game_buttons_container.controls = buttons

    def apply_filters(self, game):
        """Применяет фильтры к модификациям и сборкам"""
        compat_items = []
        for item in self.items:
            if check_version_compatibility(item, game['version']):
                compat_items.append(item)
        
        self.filtered_items = compat_items

    def on_page_load(self, event):
        """Инициализация приложения при загрузке страницы"""
        self.display_header()
        
        for game in self.games:
            button = self.build_game_button(game)
            if not self.selected_game:
                self.on_game_selected(ft.ControlClickEvent(button=button, control_data=game))
            
            game_buttons_container.controls.append(button)

    def build(self):
        """Конструкция страницы"""
        container = ft.Container(
            content=self.main_container,
            border_radius=8,
            width=ft.FIXED_WIDTH,
            height=ft.FIXED_WIDTH,
            padding=20,
            bgcolor="lightblue",
        )

        return container


def run():
    app = VersionFilterApp()
    ft.app(target=app.build)


if __name__ == "__main__":
    run()
