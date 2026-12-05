"""Check request IDs, metrics, and the payload delivered to Sentry."""
from copy import deepcopy

import sentry_sdk
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport

from app.core.config import settings
from app.main import create_app


def test_generated_and_supplied_correlation_ids(client):
    assert client.get("/menu/items").headers["X-Correlation-ID"]
    response = client.get("/menu/items", headers={"X-Correlation-ID": "menu-lr9"})
    assert response.headers["X-Correlation-ID"] == "menu-lr9"
    metrics = client.get("/metrics")
    assert 'sirius_http_requests_total{method="GET",route="/menu/items",status="200"}' in metrics.text


def test_demo_error_has_sentry_correlation_id(monkeypatch):
    events = []

    class RecordingTransport(Transport):
        def capture_envelope(self, envelope):
            events.extend(deepcopy(item.payload.json) for item in envelope.items if item.type == "event")

    monkeypatch.setenv("OBSERVABILITY_DEMO", "true")
    config = settings.model_copy(update={"DEBUG": True})
    with sentry_sdk.init(dsn="https://public@example.test/1", transport=RecordingTransport,
                         default_integrations=False):
        with TestClient(create_app(config)) as client:
            response = client.get("/_demo/observability-error",
                                  headers={"X-Correlation-ID": "error-lr9"})
    assert response.status_code == 500
    assert response.headers["X-Correlation-ID"] == "error-lr9"
    assert events[0]["tags"]["correlation_id"] == "error-lr9"
    assert events[0]["exception"]["values"][-1]["value"] == "Observability demonstration"
