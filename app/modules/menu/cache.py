"""
Кеш меню в Redis — стратегия Cache-Aside (ЛР № 4). Инфраструктурный слой.

    чтение:  есть в Redis (hit)  → отдаём из Redis, в БД не ходим;
             нет в Redis (miss)  → читаем из БД, кладём в Redis с TTL, отдаём.
    запись:  пишем в БД → после commit удаляем затронутые ключи
             (событийная инвалидация); следующее чтение заполнит кеш заново.

CachedMenuRepository — «обёртка» (паттерн Декоратор) над любым MenuRepository:
SQL или in-memory. Интерфейс у неё тот же, поэтому MenuService не меняется
и не знает, что под ним есть кеш. Ключи:

    menu:all              — всё меню,                 TTL MENU_CACHE_TTL (5 минут)
    menu:category:{id}    — категория и её блюда,     TTL CATEGORY_CACHE_TTL (10 минут)
    lock:menu:...         — блокировка от cache stampede

Чего здесь нет намеренно: get_by_id и get_by_name идут мимо кеша. По ним
сервис проверяет правила перед записью, а модуль orders вообще берёт цену
блюда из БД напрямую — деньги не должны зависеть от устаревшего кеша.
"""
import json
import logging
import random
from dataclasses import asdict
from typing import Callable, TypeVar

from redis import Redis
from redis.exceptions import LockError, RedisError

from app.core.observability import CACHE
from app.entities import Category, CategoryMenu, MenuItem
from app.modules.menu.repository import MenuRepository

logger = logging.getLogger(__name__)

T = TypeVar("T")

MENU_ALL_KEY = "menu:all"


def category_key(category_id: int) -> str:
    return f"menu:category:{category_id}"


# ---------------------------------------------------------------- JSON <-> сущности

def _encode_items(items: list[MenuItem]) -> str:
    return json.dumps([asdict(item) for item in items], ensure_ascii=False)


def _decode_items(raw: str) -> list[MenuItem]:
    return [MenuItem(**data) for data in json.loads(raw)]


def _encode_category_menu(value: CategoryMenu) -> str:
    return json.dumps(
        {"category": asdict(value.category), "items": [asdict(i) for i in value.items]},
        ensure_ascii=False,
    )


def _decode_category_menu(raw: str) -> CategoryMenu:
    data = json.loads(raw)
    return CategoryMenu(Category(**data["category"]), [MenuItem(**i) for i in data["items"]])


class MenuCache:
    """
    Низкоуровневая работа с Redis: чтение/запись JSON с TTL, блокировка, удаление.
    Любая ошибка Redis не роняет запрос: кеш — ускоритель, а не источник данных,
    поэтому без Redis меню просто читается из PostgreSQL (медленнее, но работает).
    """

    def __init__(
        self,
        redis: Redis,
        menu_ttl: int = 300,
        category_ttl: int = 600,
        lock_timeout: float = 5.0,
        lock_wait: float = 3.0,
    ):
        self.redis = redis
        self.menu_ttl = menu_ttl
        self.category_ttl = category_ttl
        self.lock_timeout = lock_timeout  # через сколько секунд блокировка снимется сама
        self.lock_wait = lock_wait        # сколько ждать, пока БД читает другой запрос

    def ttl_with_jitter(self, ttl: int) -> int:
        """
        TTL + случайные 0–10 %. Если прогрев положил тысячи ключей одновременно,
        без разброса они бы и истекли одновременно — и все разом пошли бы в БД.
        """
        return ttl + random.randint(0, ttl // 10)

    def get_or_load(
        self,
        key: str,
        ttl: int,
        loader: Callable[[], T | None],
        encode: Callable[[T], str],
        decode: Callable[[str], T],
    ) -> T | None:
        """Cache-Aside с защитой от cache stampede."""
        try:
            cached = self.redis.get(key)
        except RedisError as error:
            logger.warning("Redis недоступен (%s), %s читаем из БД", error, key)
            return loader()
        if cached is not None:
            CACHE.labels("hit").inc()
            return decode(cached)  # hit
        CACHE.labels("miss").inc()

        # Miss. Защита от cache stampede («давки»): если ключ истёк в обед, в БД
        # одновременно пошли бы сотни запросов. Поэтому в БД идёт только тот,
        # кто взял блокировку lock:<ключ>; остальные ждут её освобождения
        # и затем берут уже готовое значение из кеша.
        lock = self.redis.lock(
            f"lock:{key}", timeout=self.lock_timeout, blocking_timeout=self.lock_wait, sleep=0.02
        )
        try:
            acquired = lock.acquire()
        except RedisError:
            return loader()
        try:
            # Повторная проверка: пока мы ждали блокировку, другой запрос мог уже
            # положить значение в кеш. Если не дождались (acquired=False — первый
            # запрос завис дольше lock_wait), идём в БД сами, чтобы не ждать вечно.
            cached = self.redis.get(key)
            if cached is not None:
                return decode(cached)
            value = loader()
            if value is not None:  # «нет такой категории» не кешируем
                self.redis.set(key, encode(value), ex=self.ttl_with_jitter(ttl))
            return value
        except RedisError as error:
            logger.warning("Ошибка Redis при заполнении %s: %s", key, error)
            return loader()
        finally:
            if acquired:
                try:
                    lock.release()
                except (LockError, RedisError):
                    # Блокировка уже истекла по timeout — её снял Redis.
                    pass

    def put(self, key: str, value: str, ttl: int) -> None:
        self.redis.set(key, value, ex=self.ttl_with_jitter(ttl))

    def delete(self, keys: set[str]) -> None:
        if not keys:
            return
        try:
            self.redis.delete(*keys)
        except RedisError as error:
            # Удалить не вышло — устаревшие данные проживут не дольше TTL.
            logger.warning("Не удалось сбросить кеш %s: %s", sorted(keys), error)


class CachedMenuRepository(MenuRepository):
    """MenuRepository с кешем Redis поверх другого MenuRepository."""

    def __init__(self, inner: MenuRepository, cache: MenuCache):
        self.inner = inner
        self.cache = cache
        # Ключи, которые надо удалить после commit: удалять раньше нельзя —
        # параллельный запрос успел бы положить в кеш ещё не изменённые данные.
        self._stale_keys: set[str] = set()

    # ---------------------------------------------------------- чтение через кеш

    def list_all(self) -> list[MenuItem]:
        return self.cache.get_or_load(
            MENU_ALL_KEY, self.cache.menu_ttl, self.inner.list_all, _encode_items, _decode_items
        )

    def get_category_menu(self, category_id: int) -> CategoryMenu | None:
        return self.cache.get_or_load(
            category_key(category_id),
            self.cache.category_ttl,
            lambda: self.inner.get_category_menu(category_id),
            _encode_category_menu,
            _decode_category_menu,
        )

    # ---------------------------------------------------------- чтение без кеша

    def get_by_id(self, item_id: int) -> MenuItem | None:
        return self.inner.get_by_id(item_id)

    def get_by_name(self, name: str) -> MenuItem | None:
        return self.inner.get_by_name(name)

    def list_categories(self) -> list[Category]:
        return self.inner.list_categories()

    def get_category(self, category_id: int) -> Category | None:
        return self.inner.get_category(category_id)

    def get_category_by_name(self, name: str) -> Category | None:
        return self.inner.get_category_by_name(name)

    # ---------------------------------------------------------- запись + инвалидация

    def add(self, item: MenuItem) -> int:
        item_id = self.inner.add(item)
        self._mark_stale(item.category_id)
        return item_id

    def save(self, item: MenuItem) -> None:
        before = self.inner.get_by_id(item.id)
        self.inner.save(item)
        # Блюдо могло переехать в другую категорию — устарели обе.
        self._mark_stale(item.category_id, before.category_id if before else None)

    def add_category(self, category: Category) -> int:
        # Новой категории ещё нет в кеше, а menu:all категории не содержит.
        return self.inner.add_category(category)

    def commit(self) -> None:
        self.inner.commit()
        self.cache.delete(self._stale_keys)
        self._stale_keys = set()

    def _mark_stale(self, *category_ids: int | None) -> None:
        self._stale_keys.add(MENU_ALL_KEY)
        self._stale_keys.update(category_key(cid) for cid in category_ids if cid is not None)

    # ---------------------------------------------------------- прогрев

    def warm_up(self) -> int:
        """
        Заполняет кеш заранее (при старте приложения), чтобы первые запросы
        после деплоя не шли в БД все разом. Возвращает число записанных ключей.
        """
        self.cache.put(MENU_ALL_KEY, _encode_items(self.inner.list_all()), self.cache.menu_ttl)
        written = 1
        for category in self.inner.list_categories():
            category_menu = self.inner.get_category_menu(category.id)
            if category_menu is not None:
                self.cache.put(
                    category_key(category.id),
                    _encode_category_menu(category_menu),
                    self.cache.category_ttl,
                )
                written += 1
        return written
