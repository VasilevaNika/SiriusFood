"""
Нагрузочный тест меню (ЛР № 4): «обеденный перерыв» — сотни студентов
одновременно открывают меню.

    locust -f locustfile.py --host=http://127.0.0.1:8000
    # http://localhost:8089 → 500 пользователей, spawn rate 10

GET /menu/items открыт без токена (смотреть меню можно без входа, ЛР № 3),
поэтому ничего мокать не нужно. Автоматический замер «до/после» —
python -m scripts.loadtest.
"""
import random

from locust import HttpUser, between, tag, task

CATEGORY_IDS = range(1, 13)  # scripts/seed_menu.py создаёт 12 категорий


class MenuUser(HttpUser):
    wait_time = between(0.1, 0.5)

    @tag("menu")
    @task
    def get_menu(self):
        self.client.get("/menu/items")

    @tag("categories")
    @task
    def get_category(self):
        self.client.get(f"/menu/categories/{random.choice(CATEGORY_IDS)}", name="/menu/categories/[id]")
