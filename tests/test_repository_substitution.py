"""
Принцип подстановки Лисков: обе реализации каждого репозитория
(SQL и in-memory) проходят одни и те же тесты, поэтому сервис может
работать с любой из них без изменений.

SQL-реализация проверяется на SQLite в памяти — PostgreSQL для тестов не нужен,
а SQL-код репозиториев не использует ничего специфичного для конкретной СУБД.
"""
import asyncio
import os
from datetime import datetime, timedelta

import fakeredis
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.memory_db import MemoryDatabase
from app import models
from app.database import Base
from app.entities import Category, Delivery, MenuItem, Order, Role, User
from app.entities.refresh_token import RefreshTokenRecord
from app.modules.auth.repository import MemoryAuthRepository, SqlAuthRepository
from delivery_service.repository import MemoryDeliveryRepository, SqlDeliveryRepository
from app.modules.menu.cache import CachedMenuRepository, MenuCache
from app.modules.menu.repository import MemoryMenuRepository, SqlMenuRepository
from app.modules.orders.repository import MemoryOrderRepository, SqlOrderRepository
from app.modules.users.repository import MemoryUserRepository, SqlUserRepository


HASH = "$2b$12$" + "x" * 53


@pytest.fixture
def session():
    """
    По умолчанию — SQLite в памяти со схемой из моделей.
    Если задан TEST_DATABASE_URL (так делает CI), — настоящий PostgreSQL
    со схемой, созданной миграциями Alembic; после теста таблицы очищаются.
    """
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        engine = create_engine(url)
    else:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    if not url:
        # Роли в PostgreSQL заполняет миграция Alembic, в SQLite — тест.
        db.add_all([models.Role(name=name) for name in Role.ALL])
        db.commit()
    yield db
    db.rollback()
    if url:
        db.execute(text(
            "TRUNCATE refresh_tokens, deliveries, orders, menu_items, categories, users RESTART IDENTITY CASCADE"
        ))
        db.commit()
    db.close()
    engine.dispose()


@pytest.fixture(params=["sql", "memory", "sql+cache"])
def repos(request, session):
    """
    Набор репозиториев одного вида, работающих с общим хранилищем.
    sql+cache — SQL-репозиторий меню под кешем Redis (ЛР № 4): он обязан
    вести себя точно так же, иначе сервис заметил бы подмену.
    """
    if request.param.startswith("sql"):
        menu = SqlMenuRepository(session)
        if request.param == "sql+cache":
            menu = CachedMenuRepository(menu, MenuCache(fakeredis.FakeRedis(decode_responses=True)))
        return {
            "users": SqlUserRepository(session),
            "menu": menu,
            "orders": SqlOrderRepository(session),
            "delivery": SqlDeliveryRepository(session),
            "auth": SqlAuthRepository(session),
        }
    storage = MemoryDatabase()
    return {
        "users": MemoryUserRepository(storage),
        "menu": MemoryMenuRepository(storage),
        "orders": MemoryOrderRepository(storage),
        "delivery": MemoryDeliveryRepository(storage),
        "auth": MemoryAuthRepository(storage),
    }


def test_user_repository_contract(repos):
    users = repos["users"]
    created = users.add(User(id=None, email="lsp@sirius.ru", phone="89990000000", password_hash=HASH))
    users.commit()

    assert created.id is not None
    assert users.get_by_email("lsp@sirius.ru") == created
    assert users.get_by_email("nobody@sirius.ru") is None

    users.update_balance(created.id, 99.5)
    users.commit()
    assert users.get_by_id(created.id).balance == 99.5


def test_menu_repository_contract(repos):
    menu = repos["menu"]
    item_id = menu.add(MenuItem(id=None, name="Окрошка", price=110.0))
    menu.commit()

    item = menu.get_by_id(item_id)
    assert item == MenuItem(id=item_id, name="Окрошка", price=110.0, is_available=True)

    item.change_price(130.0)
    item.is_available = False
    menu.save(item)
    menu.commit()
    assert menu.get_by_name("Окрошка") == item
    assert menu.get_by_id(item_id + 100) is None


def test_order_repository_contract(repos):
    user = repos["users"].add(User(id=None, email="buyer@sirius.ru", balance=300.0, password_hash=HASH))
    item_id = repos["menu"].add(MenuItem(id=None, name="Пельмени", price=150.0))
    orders = repos["orders"]

    assert orders.get_user_by_id(user.id).email == "buyer@sirius.ru"
    assert orders.get_menu_item_by_id(item_id).price == 150.0

    orders.update_user_balance(user.id, 150.0)
    order_id = orders.save_order(Order(id=None, user_id=user.id, item_id=item_id, quantity=1))
    orders.commit()

    assert order_id is not None
    assert orders.get_user_by_id(user.id).balance == 150.0


def test_delivery_repository_contract(repos):
    courier = repos["users"].add(User(id=None, email="courier@sirius.ru", role=Role.COURIER, password_hash=HASH))
    item_id = repos["menu"].add(MenuItem(id=None, name="Чай", price=20.0))
    order_id = repos["orders"].save_order(
        Order(id=None, user_id=courier.id, item_id=item_id, quantity=1, status="paid")
    )
    repos["orders"].commit()
    delivery = repos["delivery"]

    async def scenario():
        assert (await delivery.get_order(order_id)).status == "paid"
        found = await delivery.get_user(courier.id)
        assert (found.role, found.is_blocked) == (Role.COURIER, False)
        assert await delivery.has_active_delivery(courier.id) is False

        new = Delivery(id=None, order_id=order_id, courier_id=courier.id, status="in_progress")
        new.id = await delivery.add_delivery(new)
        await delivery.commit()
        assert await delivery.has_active_delivery(courier.id) is True

        stored = await delivery.get_delivery(new.id)
        assert stored.customer_id == courier.id  # владелец заказа подставляется при чтении (ЛР № 6)
        assert (await delivery.get_by_order(order_id)).id == new.id
        assert await delivery.get_by_order(order_id + 100) is None
        assert [d.id for d in await delivery.list_by_courier(courier.id)] == [new.id]

        stored.start_route()  # on_the_way — курьер всё ещё занят
        await delivery.save_delivery(stored)
        await delivery.commit()
        assert await delivery.has_active_delivery(courier.id) is True

        stored.complete()
        await delivery.save_delivery(stored)
        await delivery.set_order_status(order_id, "delivered")
        await delivery.commit()

        assert (await delivery.get_delivery(new.id)).status == "completed"
        assert await delivery.has_active_delivery(courier.id) is False
        assert (await delivery.get_order(order_id)).status == "delivered"
        assert await delivery.get_delivery(new.id + 100) is None

    asyncio.run(scenario())


def test_auth_repository_contract(repos):
    user = repos["users"].add(User(id=None, email="auth@sirius.ru", password_hash=HASH))
    auth = repos["auth"]
    expires = datetime(2030, 1, 1) + timedelta(days=7)

    assert auth.get_user_by_email("auth@sirius.ru").id == user.id
    auth.add_refresh_token(RefreshTokenRecord(None, user.id, "hash-1", expires))
    auth.add_refresh_token(RefreshTokenRecord(None, user.id, "hash-2", expires))
    auth.commit()

    first = auth.get_refresh_token("hash-1")
    assert first.is_revoked is False and first.expires_at == expires
    assert auth.revoke_refresh_token(first.id) is True
    assert auth.revoke_refresh_token(first.id) is False  # повторный отзыв не проходит
    auth.revoke_all_refresh_tokens(user.id)
    auth.commit()
    assert auth.get_refresh_token("hash-2").is_revoked is True
    assert auth.get_refresh_token("unknown") is None


def test_user_access_fields_contract(repos):
    users = repos["users"]
    user = users.add(User(id=None, email="role@sirius.ru", password_hash=HASH))
    user.role, user.is_blocked = Role.COOK, True
    users.update_access(user)
    users.commit()

    stored = users.get_by_id(user.id)
    assert (stored.role, stored.is_blocked) == (Role.COOK, True)


def test_category_repository_contract(repos):
    menu = repos["menu"]
    soups = menu.add_category(Category(id=None, name="Супы"))
    menu.add(MenuItem(id=None, name="Щи", price=130.0, category_id=soups))
    menu.add(MenuItem(id=None, name="Борщ", price=150.0, category_id=soups))
    menu.add(MenuItem(id=None, name="Чай", price=20.0))
    menu.commit()

    assert menu.list_categories() == [Category(id=soups, name="Супы")]
    assert menu.get_category(soups) == Category(id=soups, name="Супы")
    assert menu.get_category_by_name("Супы").id == soups
    category_menu = menu.get_category_menu(soups)
    assert [i.name for i in category_menu.items] == ["Борщ", "Щи"]  # по алфавиту
    assert menu.get_category_menu(soups + 100) is None


def test_order_stats_contract(repos):
    user = repos["users"].add(User(id=None, email="stats@sirius.ru", password_hash=HASH))
    item_id = repos["menu"].add(MenuItem(id=None, name="Плов", price=100.0))
    orders = repos["orders"]
    day = datetime(2030, 5, 20)
    for hour, amount, status in ((9, 100.0, "processing"), (13, 250.0, "paid"), (14, 70.0, "cancelled")):
        orders.save_order(Order(id=None, user_id=user.id, item_id=item_id, quantity=1,
                                status=status, amount=amount, created_at=day.replace(hour=hour)))
    orders.save_order(Order(id=None, user_id=user.id, item_id=item_id, quantity=1,
                            amount=999.0, created_at=day - timedelta(days=1)))
    orders.commit()

    assert orders.order_stats(day, day + timedelta(days=1)) == (2, 350.0)  # отменённый не считается
    created = orders.get_order(1).created_at
    assert created == day.replace(hour=9)


def test_purge_expired_refresh_tokens_contract(repos):
    user = repos["users"].add(User(id=None, email="purge@sirius.ru", password_hash=HASH))
    auth = repos["auth"]
    now = datetime(2030, 1, 10)
    auth.add_refresh_token(RefreshTokenRecord(None, user.id, "old", now - timedelta(days=2)))
    auth.add_refresh_token(RefreshTokenRecord(None, user.id, "fresh", now + timedelta(days=5)))
    auth.commit()

    assert auth.delete_expired_refresh_tokens(now) == 1
    auth.commit()
    assert auth.get_refresh_token("old") is None
    assert auth.get_refresh_token("fresh") is not None
