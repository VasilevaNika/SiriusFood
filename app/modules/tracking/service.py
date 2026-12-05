from app.entities.errors import ForbiddenError


def snapshot(repository, order_id: int, user_id: int):
    state = repository(order_id, user_id)
    if state is None:
        raise ForbiddenError("Доступ к заказу запрещён")
    order_status, delivery_status = state
    return {"type": "status", "order_id": order_id, "order_status": order_status, "delivery_status": delivery_status}
