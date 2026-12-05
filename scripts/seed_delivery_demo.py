"""
Данные для демонстрации ЛР № 6: администратор, два курьера, студент и оплаченные заказы.

    python -m scripts.seed_delivery_demo                      # 3 оплаченных заказа
    python -m scripts.seed_delivery_demo --orders 5 --password my-demo-pass

Учётные записи (пароль у всех — из --password, по умолчанию sirius-demo-1;
только для локального стенда):
    admin@sirius.ru     — admin    (назначает курьеров)
    courier@sirius.ru   — courier
    courier2@sirius.ru  — courier
    student@sirius.ru   — student  (владелец заказов)
Существующие пользователи не пересоздаются: им выставляются роль и пароль.
Заказы создаются сразу в статусе paid — их можно передавать курьеру.
"""
import argparse

from app import models
from app.core.security import hash_password
from app.database import SessionLocal
from app.entities import Role

DEFAULT_PASSWORD = "sirius-demo-1"
ACCOUNTS = [
    ("admin@sirius.ru", Role.ADMIN),
    ("courier@sirius.ru", Role.COURIER),
    ("courier2@sirius.ru", Role.COURIER),
    ("student@sirius.ru", Role.STUDENT),
]


def ensure_user(db, email: str, role: str, password: str) -> models.User:
    role_row = db.query(models.Role).filter(models.Role.name == role).one()
    user = db.query(models.User).filter(models.User.email == email).first()
    if user is None:
        user = models.User(email=email, phone="89990000000", balance=0.0)
        db.add(user)
    user.role_id = role_row.id
    user.is_blocked = False
    user.password_hash = hash_password(password)
    db.flush()
    return user


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--orders", type=int, default=3)
    parser.add_argument("--password", default=DEFAULT_PASSWORD)
    args = parser.parse_args()

    with SessionLocal() as db:
        users = {email: ensure_user(db, email, role, args.password) for email, role in ACCOUNTS}
        item = db.query(models.MenuItem).filter(models.MenuItem.is_available.is_(True)).first()
        if item is None:
            item = models.MenuItem(name="Сырники со сметаной", price=180.0, is_available=True)
            db.add(item)
            db.flush()
        student = users["student@sirius.ru"]
        orders = []
        for _ in range(args.orders):
            order = models.Order(user_id=student.id, item_id=item.id, quantity=1, status="paid", amount=item.price)
            db.add(order)
            db.flush()
            orders.append(order.id)
        db.commit()

        print("Пользователи (id):")
        for email, role in ACCOUNTS:
            print(f"  {users[email].id:>4}  {email:<20} {role}")
        print(f"Оплаченные заказы студента: {', '.join(map(str, orders))}")
        print(f"Пароль у всех: {'из --password' if args.password != DEFAULT_PASSWORD else DEFAULT_PASSWORD}")


if __name__ == "__main__":
    main()
