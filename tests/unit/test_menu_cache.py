"""
Тесты кеша меню (ЛР № 4): hit/miss, TTL, инвалидация, cache stampede, прогрев,
работа без Redis. Вместо настоящего Redis — fakeredis, вместо PostgreSQL — хранилище в памяти.
"""
import threading
import time

import fakeredis
import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.entities import Category, MenuItem
from app.modules.menu.cache import MENU_ALL_KEY, CachedMenuRepository, MenuCache, category_key
from app.modules.menu.dependencies import warm_up_menu_cache
from app.modules.menu.repository import MemoryMenuRepository
from app.modules.menu.service import MenuService


class CountingRepository(MemoryMenuRepository):
    """Хранилище, которое считает обращения «к базе»."""

    def __init__(self, storage, delay: float = 0.0):
        super().__init__(storage)
        self.delay = delay
        self.calls = {"list_all": 0, "get_category_menu": 0}
        self._lock = threading.Lock()

    def _count(self, name):
        with self._lock:
            self.calls[name] += 1
        time.sleep(self.delay)  # «тяжёлый SQL-запрос»

    def list_all(self):
        self._count("list_all")
        return super().list_all()

    def get_category_menu(self, category_id):
        self._count("get_category_menu")
        return super().get_category_menu(category_id)


@pytest.fixture
def redis():
    return fakeredis.FakeRedis(decode_responses=True)


@pytest.fixture
def db(storage):
    storage.categories[1] = Category(id=1, name="Супы")
    storage.categories[2] = Category(id=2, name="Горячее")
    storage.menu_items[1] = MenuItem(id=1, name="Борщ", price=150.0, category_id=1)
    storage.menu_items[2] = MenuItem(id=2, name="Плов", price=120.0, category_id=2)
    storage._last_ids.update(categories=2, menu_items=2)
    return CountingRepository(storage)


@pytest.fixture
def repo(db, redis):
    return CachedMenuRepository(db, MenuCache(redis, menu_ttl=300, category_ttl=600))


# ------------------------------------------------------------------ hit / miss / TTL

def test_first_read_is_miss_second_is_hit(repo, db, redis):
    first = repo.list_all()   # miss: идём в «БД» и кладём в Redis
    second = repo.list_all()  # hit: из Redis

    assert first == second
    assert [item.name for item in second] == ["Борщ", "Плов"]
    assert db.calls["list_all"] == 1
    assert redis.exists(MENU_ALL_KEY)


def test_cached_entities_are_restored_exactly(repo):
    from_db = repo.list_all()
    from_cache = repo.list_all()

    assert from_cache == from_db
    assert isinstance(from_cache[0], MenuItem)


def test_ttl_is_set(repo, redis):
    repo.list_all()
    repo.get_category_menu(1)

    # 5 и 10 минут + разброс до 10 %, чтобы ключи не истекали одновременно.
    assert 300 <= redis.ttl(MENU_ALL_KEY) <= 330
    assert 600 <= redis.ttl(category_key(1)) <= 660


def test_expired_key_is_loaded_again(repo, db, redis):
    repo.list_all()
    redis.delete(MENU_ALL_KEY)  # так выглядит истечение TTL

    repo.list_all()

    assert db.calls["list_all"] == 2


def test_category_is_cached_separately(repo, db, redis):
    soups = repo.get_category_menu(1)
    repo.get_category_menu(1)

    assert soups.category.name == "Супы"
    assert [item.name for item in soups.items] == ["Борщ"]
    assert db.calls["get_category_menu"] == 1
    assert redis.exists(category_key(1)) and not redis.exists(category_key(2))


def test_missing_category_is_not_cached(repo, redis):
    assert repo.get_category_menu(99) is None
    assert not redis.exists(category_key(99))


# ------------------------------------------------------------------ инвалидация

def test_create_item_invalidates_menu(repo, redis):
    service = MenuService(repo)
    service.list_items()
    service.get_category_menu(1)

    service.create_item("Щи", 130.0, category_id=1)

    assert not redis.exists(MENU_ALL_KEY)
    assert not redis.exists(category_key(1))
    assert "Щи" in [item.name for item in service.list_items()]
    assert "Щи" in [item.name for item in service.get_category_menu(1).items]


def test_update_item_invalidates_menu(repo):
    service = MenuService(repo)
    service.list_items()

    service.update_item(1, price=170.0)

    assert service.list_items()[0].price == 170.0


def test_moving_item_invalidates_both_categories(repo, redis):
    service = MenuService(repo)
    service.get_category_menu(1)
    service.get_category_menu(2)

    service.update_item(1, category_id=2)  # Борщ переехал из «Супов» в «Горячее»

    assert not redis.exists(category_key(1)) and not redis.exists(category_key(2))
    assert service.get_category_menu(1).items == []
    assert {i.name for i in service.get_category_menu(2).items} == {"Борщ", "Плов"}


def test_other_categories_stay_cached(repo, redis):
    service = MenuService(repo)
    service.get_category_menu(2)

    service.create_item("Щи", 130.0, category_id=1)

    assert redis.exists(category_key(2))


def test_cache_is_cleared_only_after_commit(repo, redis):
    repo.list_all()

    repo.add(MenuItem(id=None, name="Щи", price=130.0))
    assert redis.exists(MENU_ALL_KEY)  # транзакция ещё не зафиксирована

    repo.commit()
    assert not redis.exists(MENU_ALL_KEY)


# ------------------------------------------------------------------ cache stampede

def test_stampede_only_one_request_goes_to_database(storage):
    """
    50 одновременных запросов при пустом кеше: в «БД» (которая отвечает 0,2 с)
    идёт только один, остальные ждут блокировку и получают данные из кеша.
    """
    server = fakeredis.FakeServer()
    storage.menu_items[1] = MenuItem(id=1, name="Борщ", price=150.0)
    db = CountingRepository(storage, delay=0.2)
    results, start = [], threading.Barrier(50)

    def request():
        # У каждого «запроса» своё подключение к общему Redis — как у воркеров uvicorn.
        client = fakeredis.FakeRedis(server=server, decode_responses=True)
        repo = CachedMenuRepository(db, MenuCache(client))
        start.wait()
        results.append(repo.list_all())

    threads = [threading.Thread(target=request) for _ in range(50)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert db.calls["list_all"] == 1
    assert len(results) == 50 and all(r == results[0] for r in results)


def test_without_lock_every_request_would_hit_database(storage):
    """Для сравнения: та же нагрузка без кеша — 50 запросов в БД."""
    db = CountingRepository(storage, delay=0.01)
    threads = [threading.Thread(target=db.list_all) for _ in range(50)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert db.calls["list_all"] == 50


# ------------------------------------------------------------------ прогрев

def test_warm_up_fills_cache(repo, db, redis):
    written = repo.warm_up()

    assert written == 3  # menu:all + две категории
    db.calls.update(list_all=0, get_category_menu=0)
    repo.list_all()
    repo.get_category_menu(1)
    assert db.calls == {"list_all": 0, "get_category_menu": 0}


def test_warm_up_on_startup(client, fake_redis):
    from app.core.memory_db import memory_db

    memory_db.menu_items[1] = MenuItem(id=1, name="Борщ", price=150.0)

    assert warm_up_menu_cache(fake_redis) == 1
    assert "Борщ" in fake_redis.get(MENU_ALL_KEY)


def test_warm_up_never_breaks_startup():
    assert warm_up_menu_cache(BrokenRedis()) == 0


# ------------------------------------------------------------------ Redis недоступен

class BrokenRedis:
    """Redis, который «упал»: любая команда — ошибка соединения."""

    def __getattr__(self, name):
        def fail(*args, **kwargs):
            raise RedisConnectionError("Redis недоступен")
        return fail


def test_menu_works_without_redis(db):
    repo = CachedMenuRepository(db, MenuCache(BrokenRedis()))

    assert [item.name for item in repo.list_all()] == ["Борщ", "Плов"]
    assert repo.get_category_menu(1).category.name == "Супы"


def test_write_works_without_redis(db, storage):
    service = MenuService(CachedMenuRepository(db, MenuCache(BrokenRedis())))

    service.create_item("Щи", 130.0)

    assert "Щи" in [item.name for item in storage.menu_items.values()]


# ------------------------------------------------------------------ через HTTP

def test_api_shows_new_item_immediately(client, make_user, fake_redis):
    _, cook = make_user("cook@sirius.ru", role="cook")
    client.post("/menu/items", json={"name": "Гречка", "price": 60}, headers=cook)
    assert [i["name"] for i in client.get("/menu/items").json()] == ["Гречка"]
    assert fake_redis.exists(MENU_ALL_KEY)  # меню легло в кеш

    client.post("/menu/items", json={"name": "Плов", "price": 120}, headers=cook)

    assert [i["name"] for i in client.get("/menu/items").json()] == ["Гречка", "Плов"]
