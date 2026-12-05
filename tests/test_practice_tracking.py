import pytest
from starlette.websockets import WebSocketDisconnect

from tests.conftest import bearer


def test_tracking_requires_owner_and_reports_current_status(client, make_user, monkeypatch):
    owner, headers = make_user("tracker@example.org")
    other, _ = make_user("other-tracker@example.org")
    from app.modules.tracking import router

    state = ["processing", None]
    monkeypatch.setattr(router, "read_order", lambda order, user: tuple(state) if (order, user) == (7, owner) else None)
    monkeypatch.setattr(router, "HEARTBEAT_SECONDS", 0.03)

    def token(user_id):
        return bearer(user_id)["Authorization"].split()[1]

    with client.websocket_connect("/ws/orders/7") as ws:
        ws.send_json({"token": token(other)})
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_json()
        assert error.value.code == 4403

    with client.websocket_connect("/ws/orders/7") as ws:
        ws.send_json({"token": headers["Authorization"].split()[1]})
        assert ws.receive_json()["order_status"] == "processing"
        state[:] = ["paid", "on_the_way"]
        assert ws.receive_json()["type"] == "ping"
        ws.send_json({"type": "pong"})
        assert ws.receive_json()["delivery_status"] == "on_the_way"

    with client.websocket_connect("/ws/orders/7") as ws:
        ws.send_json({"token": token(owner)})
        assert ws.receive_json()["delivery_status"] == "on_the_way"


def test_tracking_rejects_invalid_jwt(client):
    with client.websocket_connect("/ws/orders/7") as ws:
        ws.send_json({"token": "invalid"})
        with pytest.raises(WebSocketDisconnect) as error:
            ws.receive_json()
        assert error.value.code == 4401
