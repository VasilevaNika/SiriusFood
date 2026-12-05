"""
Тесты безопасности.

Обязательные сценарии из задания:
  * без токена — 401;
  * чужая роль — 403;
  * чужой объект — 403 (IDOR);
  * rate limiting — 429.
Плюс подделанные и просроченные токены, ротация refresh-токенов,
блокировка, хранение паролей и настройки Secure by Default.
"""
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from jose import jwt
from pydantic import ValidationError
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.config import Settings, settings
from app.core.memory_db import memory_db
from app.core.redis import get_redis
from app.entities import MenuItem, Order
from app.entities.delivery import Delivery
from app.main import app, create_app
from tests.conftest import PASSWORD, bearer


def login(client, email, password=PASSWORD):
    return client.post("/auth/login", json={"email": email, "password": password})


# --------------------------------------------------------------------------- 401


PROTECTED_ENDPOINTS = [
    ("post", "/orders/create"),
    ("get", "/orders/my"),
    ("get", "/orders/1"),
    ("post", "/orders/1/cancel"),
    ("get", "/kitchen/orders"),
    ("post", "/kitchen/orders/1/confirm"),
    ("get", "/users/me"),
    ("post", "/users/1/topup?amount=10"),
    ("patch", "/users/1/role"),
    ("post", "/menu/items"),
    ("patch", "/menu/items/1"),
    ("post", "/menu/categories"),
    ("post", "/delivery/assign"),
    ("get", "/delivery/my"),
    ("get", "/delivery/1"),
    ("patch", "/delivery/1/complete"),
]


@pytest.mark.parametrize(("method", "url"), PROTECTED_ENDPOINTS)
def test_without_token_401(client, method, url):
    response = getattr(client, method)(url)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def _token(payload: dict, key: str = settings.SECRET_KEY, algorithm: str = "HS256") -> str:
    return jwt.encode(payload, key, algorithm=algorithm)


def test_invalid_tokens_401(client, make_user):
    user_id, _ = make_user("student@sirius.ru")
    now = datetime.now(timezone.utc)
    good_claims = {"sub": str(user_id), "type": "access", "exp": now + timedelta(minutes=5)}

    bad_tokens = {
        "мусор вместо токена": "not-a-jwt",
        "подписан чужим ключом": _token(good_claims, key="x" * 40),
        "срок истёк": _token({**good_claims, "exp": now - timedelta(seconds=1)}),
        "refresh вместо access": _token({**good_claims, "type": "refresh"}),
        "без sub": _token({"type": "access", "exp": now + timedelta(minutes=5)}),
        "несуществующий пользователь": _token({**good_claims, "sub": "999"}),
    }
    for reason, token in bad_tokens.items():
        response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
        assert response.status_code == 401, reason


def test_unsigned_token_alg_none_rejected(client, make_user):
    user_id, _ = make_user("student@sirius.ru")
    # Токен с alg=none: подписи нет совсем, payload можно написать какой угодно.
    header = "eyJhbGciOiJub25lIiwidHlwIjoiSldUIn0"
    unsigned = _token({"sub": str(user_id), "type": "access"}).split(".")[1]
    token = f"{header}.{unsigned}."

    assert client.get("/users/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_wrong_password_and_unknown_email_look_the_same(client, make_user):
    make_user("student@sirius.ru")

    wrong_password = login(client, "student@sirius.ru", "wrong-password")
    unknown_email = login(client, "nobody@sirius.ru")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json() == {"detail": "Неверный email или пароль"}


# --------------------------------------------------------------------------- 403: роль


WRONG_ROLE_CASES = [
    ("student", "get", "/kitchen/orders", None),
    ("courier", "get", "/kitchen/orders", None),
    ("cook", "post", "/orders/create", {"item_id": 1, "quantity": 1}),
    ("student", "post", "/menu/items", {"name": "Шаурма", "price": 200}),
    ("courier", "patch", "/menu/items/1", {"price": 1}),
    ("student", "post", "/menu/categories", {"name": "Десерты"}),
    ("student", "post", "/delivery/assign", {"order_id": 1, "courier_id": 1}),
    ("cook", "post", "/delivery/assign", {"order_id": 1, "courier_id": 1}),
    ("student", "get", "/delivery/my", None),
    ("student", "patch", "/delivery/1/complete", None),
    ("cook", "patch", "/users/1/role", {"role": "admin"}),
]


@pytest.mark.parametrize(("role", "method", "url", "body"), WRONG_ROLE_CASES)
def test_wrong_role_403(client, make_user, role, method, url, body):
    _, headers = make_user("someone@sirius.ru", role=role)
    kwargs = {"headers": headers}
    if body is not None:
        kwargs["json"] = body

    response = getattr(client, method)(url, **kwargs)

    assert response.status_code == 403


def test_student_cannot_promote_himself(client, make_user):
    user_id, headers = make_user("student@sirius.ru")

    response = client.patch(f"/users/{user_id}/role", json={"role": "admin"}, headers=headers)

    assert response.status_code == 403
    assert memory_db.users[user_id].role == "student"


# --------------------------------------------------------------------------- 403: чужой объект (IDOR)


@pytest.fixture
def two_students_and_order(client, make_user):
    """Студент A с заказом и студент B, который пытается до него добраться."""
    owner_id, owner = make_user("a@sirius.ru", balance=500)
    stranger_id, stranger = make_user("b@sirius.ru", balance=500)
    memory_db.menu_items[1] = MenuItem(id=1, name="Плов", price=120)
    order_id = client.post(
        "/orders/create", json={"item_id": 1, "quantity": 1}, headers=owner
    ).json()["order_id"]
    return {"owner_id": owner_id, "owner": owner, "stranger_id": stranger_id,
            "stranger": stranger, "order_id": order_id}


def test_foreign_order_cancel_403(client, two_students_and_order):
    ctx = two_students_and_order

    response = client.post(f"/orders/{ctx['order_id']}/cancel", headers=ctx["stranger"])

    assert response.status_code == 403
    # Заказ не отменён, деньги не вернулись и никому не начислились.
    assert memory_db.orders[ctx["order_id"]].status == "processing"
    assert memory_db.users[ctx["owner_id"]].balance == 380
    assert memory_db.users[ctx["stranger_id"]].balance == 500


def test_foreign_order_view_403(client, two_students_and_order):
    ctx = two_students_and_order

    assert client.get(f"/orders/{ctx['order_id']}", headers=ctx["stranger"]).status_code == 403
    assert client.get(f"/orders/{ctx['order_id']}", headers=ctx["owner"]).status_code == 200
    assert client.get("/orders/my", headers=ctx["stranger"]).json() == []


def test_foreign_balance_top_up_403(client, two_students_and_order):
    ctx = two_students_and_order

    response = client.post(
        f"/users/{ctx['owner_id']}/topup", params={"amount": 100}, headers=ctx["stranger"]
    )

    assert response.status_code == 403
    assert memory_db.users[ctx["owner_id"]].balance == 380


def test_user_id_in_payload_is_ignored(client, two_students_and_order):
    """Попытка оформить заказ «от имени» другого студента через user_id в теле."""
    ctx = two_students_and_order

    response = client.post(
        "/orders/create",
        json={"user_id": ctx["owner_id"], "item_id": 1, "quantity": 1},
        headers=ctx["stranger"],
    )

    order = memory_db.orders[response.json()["order_id"]]
    assert order.user_id == ctx["stranger_id"]
    assert memory_db.users[ctx["owner_id"]].balance == 380  # у владельца не списано


@pytest.fixture
def delivery_ctx(client, make_user):
    owner_id, owner = make_user("owner@sirius.ru")
    _, stranger = make_user("stranger@sirius.ru")
    courier_id, courier = make_user("courier@sirius.ru", role="courier")
    _, other_courier = make_user("courier2@sirius.ru", role="courier")
    memory_db.orders[1] = Order(id=1, user_id=owner_id, item_id=1, quantity=1, status="paid")
    memory_db.deliveries[1] = Delivery(id=1, order_id=1, courier_id=courier_id, status="in_progress")
    return {"owner": owner, "stranger": stranger, "courier": courier, "other_courier": other_courier}


def test_foreign_delivery_view_403(client, delivery_ctx):
    assert client.get("/delivery/1", headers=delivery_ctx["stranger"]).status_code == 403
    assert client.get("/delivery/1", headers=delivery_ctx["other_courier"]).status_code == 403
    assert client.get("/delivery/1", headers=delivery_ctx["owner"]).status_code == 200
    assert client.get("/delivery/1", headers=delivery_ctx["courier"]).status_code == 200
    assert client.get("/delivery/my", headers=delivery_ctx["other_courier"]).json() == []


def test_foreign_delivery_complete_403(client, delivery_ctx):
    response = client.patch("/delivery/1/complete", headers=delivery_ctx["other_courier"])

    assert response.status_code == 403
    assert memory_db.deliveries[1].status == "in_progress"


# --------------------------------------------------------------------------- 429


def test_login_rate_limit_429(client, make_user):
    make_user("student@sirius.ru")

    statuses = [login(client, "student@sirius.ru", "wrong-password").status_code for _ in range(6)]

    assert statuses == [401] * 5 + [429]
    blocked = login(client, "student@sirius.ru")  # даже с верным паролем
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) >= 1


def test_rate_limit_shared_between_login_endpoints(client, make_user):
    """Чередование /auth/login и /auth/token не обходит лимит."""
    make_user("student@sirius.ru")
    for _ in range(3):
        login(client, "student@sirius.ru", "wrong-password")
    for _ in range(2):
        client.post("/auth/token", data={"username": "student@sirius.ru", "password": "x"})

    assert client.post("/auth/token", data={"username": "a", "password": "b"}).status_code == 429


def test_rate_limit_fails_closed_without_redis(client):
    class BrokenRedis:
        def pipeline(self):
            raise RedisConnectionError("Redis недоступен")

    app.dependency_overrides[get_redis] = lambda: BrokenRedis()

    assert login(client, "student@sirius.ru").status_code == 503


# --------------------------------------------------------------------------- токены и сессии


def test_login_returns_working_tokens(client, make_user):
    make_user("student@sirius.ru")

    tokens = login(client, "student@sirius.ru").json()

    assert tokens["token_type"] == "bearer"
    me = client.get("/users/me", headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert me.json()["email"] == "student@sirius.ru"
    # refresh-токен нельзя использовать вместо access.
    as_access = client.get("/users/me", headers={"Authorization": f"Bearer {tokens['refresh_token']}"})
    assert as_access.status_code == 401


def test_refresh_rotation(client, make_user):
    make_user("student@sirius.ru")
    first = login(client, "student@sirius.ru").json()

    second = client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]})

    assert second.status_code == 200
    assert second.json()["refresh_token"] != first["refresh_token"]
    # Старый refresh-токен больше не работает.
    assert client.post("/auth/refresh", json={"refresh_token": first["refresh_token"]}).status_code == 401


def test_refresh_reuse_revokes_all_sessions(client, make_user):
    """Злоумышленник украл refresh-токен и воспользовался им после владельца."""
    make_user("student@sirius.ru")
    stolen = login(client, "student@sirius.ru").json()["refresh_token"]
    other_device = login(client, "student@sirius.ru").json()["refresh_token"]
    legit = client.post("/auth/refresh", json={"refresh_token": stolen}).json()["refresh_token"]

    reuse = client.post("/auth/refresh", json={"refresh_token": stolen})

    assert reuse.status_code == 401
    # Сброшены все сессии пользователя: и свежая, и на другом устройстве.
    assert client.post("/auth/refresh", json={"refresh_token": legit}).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": other_device}).status_code == 401


def test_logout_revokes_refresh_token(client, make_user):
    make_user("student@sirius.ru")
    tokens = login(client, "student@sirius.ru").json()

    client.post("/auth/logout", json={"refresh_token": tokens["refresh_token"]})

    assert client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401


def test_blocked_user_is_rejected(client, make_user):
    user_id, headers = make_user("student@sirius.ru")
    _, admin = make_user("admin@sirius.ru", role="admin")
    tokens = login(client, "student@sirius.ru").json()

    client.patch(f"/users/{user_id}/block", json={"is_blocked": True}, headers=admin)

    assert client.get("/users/me", headers=headers).status_code == 403
    assert login(client, "student@sirius.ru").status_code == 403
    assert client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 403


# --------------------------------------------------------------------------- пароли


def test_password_is_stored_as_bcrypt_hash(client):
    client.post("/users/register", json={"email": "s@sirius.ru", "password": PASSWORD})

    stored = memory_db.users[1].password_hash
    assert PASSWORD not in stored
    assert stored.startswith("$2b$")


def test_legacy_user_without_password_cannot_log_in(client, make_user):
    """Пользователи из MVP после миграции получили хеш-заглушку «!»."""
    user_id, _ = make_user("old@sirius.ru")
    memory_db.users[user_id].password_hash = "!"

    assert login(client, "old@sirius.ru", "!").status_code == 401


def test_too_long_password_rejected(client):
    response = client.post(
        "/users/register", json={"email": "long@sirius.ru", "password": "я" * 40}
    )

    assert response.status_code == 422  # 80 байт > 72, bcrypt молча обрезал бы пароль


# --------------------------------------------------------------------------- Secure by Default


def _settings(**overrides) -> Settings:
    base = {"SECRET_KEY": "k" * 40, "DATABASE_URL": "sqlite://", "_env_file": None}
    return Settings(**{**base, **overrides})


def test_swagger_disabled_in_production():
    production = TestClient(create_app(_settings(DEBUG=False)))

    assert production.get("/docs").status_code == 404
    assert production.get("/openapi.json").status_code == 404


def test_swagger_enabled_in_debug():
    development = TestClient(create_app(_settings(DEBUG=True)))

    assert development.get("/docs").status_code == 200


def test_cors_allows_only_configured_origins():
    web = TestClient(create_app(_settings(ALLOWED_ORIGINS=["https://sirius-food.ru"])))
    preflight = {"Access-Control-Request-Method": "GET"}

    allowed = web.options("/menu/items", headers={"Origin": "https://sirius-food.ru", **preflight})
    foreign = web.options("/menu/items", headers={"Origin": "https://evil.example", **preflight})

    assert allowed.headers["access-control-allow-origin"] == "https://sirius-food.ru"
    assert "access-control-allow-origin" not in foreign.headers


@pytest.mark.parametrize("weak_key", ["secret", "your-super-secret-key-change-in-production", "short"])
def test_weak_secret_key_rejected(weak_key):
    with pytest.raises(ValidationError):
        _settings(SECRET_KEY=weak_key)


def test_secret_key_is_required(monkeypatch):
    monkeypatch.delenv("SECRET_KEY")
    with pytest.raises(ValidationError):
        Settings(DATABASE_URL="sqlite://", _env_file=None)


def test_access_token_contains_no_personal_data(client, make_user):
    make_user("student@sirius.ru", balance=1000)
    access = login(client, "student@sirius.ru").json()["access_token"]

    claims = jwt.get_unverified_claims(access)  # payload читается без ключа!

    assert set(claims) == {"sub", "type", "iat", "exp", "jti"}
    assert "student@sirius.ru" not in str(claims)


def test_bearer_helper_matches_real_login(client, make_user):
    """Фикстура make_user выдаёт такие же access-токены, как /auth/login."""
    user_id, _ = make_user("student@sirius.ru")
    assert client.get("/users/me", headers=bearer(user_id)).status_code == 200
