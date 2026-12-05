"""
Проверка, что для авторизованных пользователей внешнее поведение API
не изменилось: те же пути, коды ответов и структура JSON, что в MVP-версии.
"""
from app.core.memory_db import memory_db
from app.entities import Order
from tests.conftest import PASSWORD


def register(client, email="student@sirius.ru", phone="89991234567"):
    return client.post(
        "/users/register",
        json={"email": email, "password": PASSWORD, "phone": phone},
    )


def test_register_response(client):
    response = register(client)

    assert response.status_code == 200
    assert response.json() == {"status": "success", "user_id": 1, "email": "student@sirius.ru"}


def test_register_errors(client):
    register(client)
    assert register(client).json() == {"detail": "Пользователь с таким email уже зарегистрирован"}

    bad_phone = register(client, "x@sirius.ru", phone="123")
    assert bad_phone.status_code == 400
    assert bad_phone.json() == {"detail": "Некорректный формат номера телефона"}

    short_password = client.post("/users/register", json={"email": "y@sirius.ru", "password": "123"})
    assert short_password.status_code == 422


def test_top_up_response_and_errors(client, make_user):
    user_id, headers = make_user("student@sirius.ru")
    url = f"/users/{user_id}/topup"

    assert client.post(url, params={"amount": 300}, headers=headers).json() == {
        "status": "success",
        "new_balance": 300.0,
    }
    assert client.post(url, params={"amount": 0}, headers=headers).status_code == 400
    assert client.post(url, params={"amount": 60000}, headers=headers).status_code == 400


def test_profile(client, make_user):
    _, headers = make_user("student@sirius.ru", balance=42)

    profile = client.get("/users/me", headers=headers).json()

    assert profile["email"] == "student@sirius.ru"
    assert profile["balance"] == 42
    assert profile["role"] == "student"
    assert "password_hash" not in profile


def test_menu_create_and_update(client, make_user):
    _, cook = make_user("cook@sirius.ru", role="cook")

    assert client.post("/menu/items", json={"name": "Гречка", "price": 60}, headers=cook).json() == {
        "status": "success",
        "item_id": 1,
    }
    assert client.post("/menu/items", json={"name": "Гречка", "price": 60}, headers=cook).status_code == 400
    assert client.post("/menu/items", json={"name": "Г", "price": 60}, headers=cook).json() == {
        "detail": "Название блюда слишком короткое"
    }

    assert client.patch("/menu/items/1", json={"price": 70}, headers=cook).json() == {
        "status": "success",
        "item_id": 1,
    }
    assert client.patch("/menu/items/1", json={"price": 0}, headers=cook).status_code == 400
    assert client.patch("/menu/items/99", json={"price": 0}, headers=cook).status_code == 404

    # Посмотреть меню может кто угодно, даже без токена.
    assert client.get("/menu/items").json() == [
        {"id": 1, "name": "Гречка", "price": 70.0, "is_available": True, "category_id": None}
    ]


def test_public_menu_item_detail(client, make_user):
    _, headers = make_user("detail-cook@sirius.ru", role="cook")
    created = client.post("/menu/items", json={"name": "Сырники", "price": 150}, headers=headers)
    item_id = created.json()["item_id"]
    response = client.get(f"/menu/items/{item_id}")
    assert response.status_code == 200
    assert response.json()["name"] == "Сырники"
    assert response.json()["price"] == 150
    assert client.get("/menu/items/999999").status_code == 404


def test_order_flow(client, make_user):
    user_id, headers = make_user("student@sirius.ru", balance=200)
    _, cook = make_user("cook@sirius.ru", role="cook")
    client.post("/menu/items", json={"name": "Плов", "price": 120}, headers=cook)

    response = client.post("/orders/create", json={"item_id": 1, "quantity": 1}, headers=headers)

    assert response.json() == {"status": "success", "order_id": 1}
    assert memory_db.users[user_id].balance == 80.0
    assert client.get("/orders/my", headers=headers).json() == [
        {"id": 1, "item_id": 1, "quantity": 1, "status": "processing", "amount": 120.0}
    ]

    expensive = client.post("/orders/create", json={"item_id": 1, "quantity": 1}, headers=headers)
    assert expensive.status_code == 400
    assert expensive.json() == {"detail": "Недостаточно средств на балансе студента"}

    # Отмена своего заказа возвращает деньги.
    assert client.post("/orders/1/cancel", headers=headers).json() == {"status": "success"}
    assert memory_db.users[user_id].balance == 200.0
    assert client.post("/orders/1/cancel", headers=headers).status_code == 400


def test_order_errors(client, make_user):
    _, headers = make_user("student@sirius.ru")

    zero = client.post("/orders/create", json={"item_id": 1, "quantity": 0}, headers=headers)
    assert zero.status_code == 400

    no_item = client.post("/orders/create", json={"item_id": 5, "quantity": 1}, headers=headers)
    assert no_item.status_code == 404
    assert no_item.json() == {"detail": "Блюдо не найдено"}

    assert client.post("/orders/77/cancel", headers=headers).status_code == 404


def test_kitchen_and_delivery_flow(client, make_user):
    student_id, student = make_user("student@sirius.ru")
    _, cook = make_user("cook@sirius.ru", role="cook")
    courier_id, courier = make_user("courier@sirius.ru", role="courier")
    _, admin = make_user("admin@sirius.ru", role="admin")
    memory_db.orders[1] = Order(id=1, user_id=student_id, item_id=1, quantity=1, amount=50)
    memory_db._last_ids["orders"] = 1

    assert [o["id"] for o in client.get("/kitchen/orders", headers=cook).json()] == [1]
    assert client.post("/kitchen/orders/1/confirm", headers=cook).json() == {
        "status": "success",
        "order_status": "paid",
    }

    assigned = client.post(
        "/delivery/assign", json={"order_id": 1, "courier_id": courier_id}, headers=admin
    )
    assert assigned.json() == {"status": "success", "delivery_id": 1}

    assert client.get("/delivery/1", headers=student).json()["status"] == "in_progress"
    assert [d["id"] for d in client.get("/delivery/my", headers=courier).json()] == [1]

    assert client.patch("/delivery/1/complete", headers=courier).json() == {"status": "success"}
    assert memory_db.orders[1].status == "delivered"
    assert client.patch("/delivery/1/complete", headers=courier).status_code == 400
    assert client.patch("/delivery/9/complete", headers=courier).status_code == 404


def test_menu_categories(client, make_user):
    _, cook = make_user("cook@sirius.ru", role="cook")
    assert client.post("/menu/categories", json={"name": "Супы"}, headers=cook).json() == {
        "status": "success",
        "category_id": 1,
    }
    client.post("/menu/items", json={"name": "Борщ", "price": 150, "category_id": 1}, headers=cook)

    assert client.get("/menu/categories").json() == [{"id": 1, "name": "Супы"}]
    assert client.get("/menu/categories/1").json() == {
        "id": 1,
        "name": "Супы",
        "items": [
            {"id": 1, "name": "Борщ", "price": 150.0, "is_available": True, "category_id": 1}
        ],
    }
    assert client.get("/menu/categories/9").status_code == 404
    unknown = client.post("/menu/items", json={"name": "Щи", "price": 90, "category_id": 9}, headers=cook)
    assert unknown.status_code == 404
