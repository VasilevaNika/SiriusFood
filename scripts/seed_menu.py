"""
Наполняет меню для нагрузочного теста: 12 категорий по 25 блюд (300 позиций),
как в большой столовой. Повторный запуск ничего не дублирует.

    python -m scripts.seed_menu
"""
from app.database import SessionLocal
from app.modules.menu.repository import SqlMenuRepository
from app.modules.menu.service import MenuService

CATEGORIES = [
    "Завтраки", "Каши", "Супы", "Салаты", "Горячее", "Гарниры",
    "Выпечка", "Десерты", "Напитки", "Блины", "Вегетарианское", "Комплексные обеды",
]
ITEMS_PER_CATEGORY = 25


def main() -> None:
    with SessionLocal() as db:
        # Без кеша: сид пишет прямо в БД, а кеш сбросится сам по TTL
        # или его сбросит scripts/loadtest.py перед замером.
        service = MenuService(SqlMenuRepository(db))
        created = 0
        for number, name in enumerate(CATEGORIES, start=1):
            existing = service.repository.get_category_by_name(name)
            category_id = existing.id if existing else service.create_category(name)
            for index in range(1, ITEMS_PER_CATEGORY + 1):
                title = f"{name} — блюдо {index}"
                existing_item = service.repository.get_by_name(title)
                if existing_item is None:
                    service.create_item(title, price=50.0 + number * 10 + index, category_id=category_id)
                    created += 1
                elif existing_item.category_id != category_id:
                    service.update_item(existing_item.id, category_id=category_id)
        print(f"Добавлено блюд: {created}, всего в меню: {len(service.list_items())}")


if __name__ == "__main__":
    main()
