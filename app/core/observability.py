"""Correlation, structured diagnostics and HTTP metrics for Lab 9."""
import logging
import os
import re
import sys
from time import perf_counter
from uuid import uuid4

import sentry_sdk
import structlog
from fastapi import Request
from starlette.responses import JSONResponse
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from prometheus_client import Counter, Gauge, Histogram

from app.database import engine

ID_HEADER = "X-Correlation-ID"
REQUESTS = Counter("sirius_http_requests", "Completed API requests", ["method", "route", "status"])
LATENCY = Histogram("sirius_http_duration_seconds", "API latency", ["method", "route"])
CACHE = Counter("sirius_menu_cache", "Initial menu cache lookup", ["result"])
POOL = Gauge("sirius_db_connections_checked_out", "Active connections held from the API pool")
POOL.set_function(lambda: engine.pool.checkedout() if hasattr(engine.pool, "checkedout") else 0)
log = structlog.get_logger()


def configure(service):
    shared = [
        structlog.contextvars.merge_contextvars,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]
    renderer = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta,
                    structlog.processors.JSONRenderer()],
    )
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(renderer)
    logging.basicConfig(handlers=[handler], level=logging.INFO, force=True)
    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
    )
    structlog.contextvars.bind_contextvars(service=service)
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")
    if endpoint and isinstance(trace.get_tracer_provider(), trace.ProxyTracerProvider):
        provider = TracerProvider(resource=Resource.create({"service.name": service}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)
    dsn = os.getenv("SENTRY_DSN")
    if dsn and not sentry_sdk.is_initialized():
        sentry_sdk.init(dsn=dsn, send_default_pii=False, default_integrations=False)


def capture(error, correlation_id):
    if sentry_sdk.is_initialized():
        with sentry_sdk.new_scope() as scope:
            scope.set_tag("correlation_id", correlation_id)
            sentry_sdk.capture_exception(error)


async def observe_request(request: Request, call_next):
    supplied = request.headers.get(ID_HEADER, "")
    correlation_id = supplied if re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", supplied) else str(uuid4())
    request.state.correlation_id = correlation_id
    tokens = structlog.contextvars.bind_contextvars(correlation_id=correlation_id, service="sirius-api")
    start = perf_counter()
    status = 500
    tracer = trace.get_tracer(__name__)
    try:
        with tracer.start_as_current_span(f"HTTP {request.method}", kind=trace.SpanKind.SERVER) as span:
            span.set_attribute("sirius.correlation_id", correlation_id)
            try:
                response = await call_next(request)
                status = response.status_code
                response.headers[ID_HEADER] = correlation_id
                return response
            except Exception as error:
                span.record_exception(error)
                capture(error, correlation_id)
                log.exception("request_failed")
                return JSONResponse({"detail": "Internal server error"}, 500, {ID_HEADER: correlation_id})
            finally:
                route = getattr(request.scope.get("route"), "path", "unmatched")
                elapsed = perf_counter() - start
                span.update_name(f"{request.method} {route}")
                span.set_attribute("http.response.status_code", status)
                if status >= 500:
                    span.set_status(trace.StatusCode.ERROR)
                REQUESTS.labels(request.method, route, status).inc()
                LATENCY.labels(request.method, route).observe(elapsed)
                if route != "/metrics":
                    log.info("http_request", method=request.method, route=route, status=status,
                             duration_ms=round(elapsed * 1000, 2))
    finally:
        structlog.contextvars.reset_contextvars(**tokens)
