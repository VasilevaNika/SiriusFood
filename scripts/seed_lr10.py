"""Create isolated checkout data and print a short-lived demo access token."""
import json
from uuid import uuid4

from sqlalchemy import select

from app import models
from app.core.jwt import create_access_token
from app.database import SessionLocal


def main():
    suffix = uuid4().hex[:12]
    with SessionLocal.begin() as db:
        role = db.scalar(select(models.Role).where(models.Role.name == "student"))
        user = models.User(email=f"lr10-{suffix}@example.test", role_id=role.id,
                           balance=100000, password_hash="!", is_blocked=False)
        item = models.MenuItem(name=f"ЛР10 — {suffix}", price=10, is_available=True)
        db.add_all([user, item])
        db.flush()
        config = {"item_id": item.id, "token": create_access_token(user.id)}
    print(json.dumps(config))


if __name__ == "__main__":
    main()
