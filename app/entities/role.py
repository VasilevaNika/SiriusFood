"""Роли пользователей (RBAC)."""


class Role:
    STUDENT = "student"
    COOK = "cook"
    COURIER = "courier"
    ADMIN = "admin"

    ALL = (STUDENT, COOK, COURIER, ADMIN)
