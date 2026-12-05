"""
gRPC-клиент микросервиса доставки (инфраструктурный слой монолита, ЛР № 6).

Адаптер между бизнес-логикой монолита и сетью: реализует DeliveryGateway,
поэтому DeliveryService не знает ни про gRPC, ни про protobuf.

Отказоустойчивость — то, без чего сетевой вызов нельзя ставить на место вызова функции:
  * deadline (DELIVERY_GRPC_TIMEOUT) у каждого unary-вызова — не ждём вечно,
    если сервис завис; истёк — UpstreamTimeoutError (HTTP 504);
  * UNAVAILABLE (сервис не запущен, соединение оборвалось) — UpstreamUnavailableError (HTTP 503);
  * повторы с паузой 0.2 → 0.4 с — только для ЧТЕНИЙ (GetDelivery, ListCourierDeliveries).
    Запись повторять нельзя: AssignCourier мог выполниться, а потерялся лишь ответ;
  * размыкатель цепи (app/core/circuit_breaker.py): после нескольких сбоев подряд
    запросы сразу получают 503 с Retry-After, не дожидаясь таймаута;
  * ответы работающего сервиса переводятся обратно в доменные ошибки:
    NOT_FOUND -> NotFoundError (404), PERMISSION_DENIED -> ForbiddenError (403),
    FAILED_PRECONDITION / INVALID_ARGUMENT -> RuleViolationError (400).

Один канал (HTTP/2-соединение) на весь процесс: по нему одновременно идут все
вызовы — HTTP/2 мультиплексирует их, новое TCP-соединение на запрос не нужно.
"""
import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime

import grpc

from app.core.circuit_breaker import CircuitBreaker
from app.core.config import settings
from app.entities import Delivery
from app.entities.errors import (
    ForbiddenError,
    NotFoundError,
    RuleViolationError,
    UpstreamError,
    UpstreamTimeoutError,
    UpstreamUnavailableError,
)
from app.modules.delivery.repository import DeliveryGateway
from delivery_contract import delivery_pb2 as pb
from delivery_contract import delivery_pb2_grpc as pb_grpc

logger = logging.getLogger(__name__)

UNAVAILABLE_MESSAGE = "Сервис доставки временно недоступен, повторите позже"
TIMEOUT_MESSAGE = "Сервис доставки не ответил вовремя"
RETRY_PAUSE = 0.2  # первая пауза перед повтором чтения, дальше удваивается

# Коды, которые означают «сервис не смог ответить», — считаются сбоями для размыкателя.
NETWORK_FAILURES = {grpc.StatusCode.UNAVAILABLE, grpc.StatusCode.DEADLINE_EXCEEDED}


@dataclass(frozen=True)
class TrackedStatus:
    delivery_id: int
    status: str
    description: str
    changed_at: datetime


@dataclass(frozen=True)
class ChatEntry:
    delivery_id: int
    sender_id: int
    sender_role: str  # customer | courier | system
    text: str
    sent_at: datetime


# --- protobuf -> сущности монолита ---

def state_from_pb(state: int) -> str:
    """DELIVERY_STATE_ON_THE_WAY -> 'on_the_way'."""
    return pb.DeliveryState.Name(state).removeprefix("DELIVERY_STATE_").lower()


def delivery_from_pb(message: pb.Delivery) -> Delivery:
    return Delivery(
        id=message.id,
        order_id=message.order_id,
        courier_id=message.courier_id or None,
        status=state_from_pb(message.state),
        customer_id=message.customer_id or None,
    )


def translate_rpc_error(error: grpc.RpcError) -> Exception:
    """Код статуса gRPC -> доменная ошибка монолита."""
    code, details = error.code(), error.details() or ""
    if code == grpc.StatusCode.NOT_FOUND:
        return NotFoundError(details or "Не найдено")
    if code == grpc.StatusCode.PERMISSION_DENIED:
        return ForbiddenError(details or "Доступ запрещён")
    if code in (grpc.StatusCode.FAILED_PRECONDITION, grpc.StatusCode.INVALID_ARGUMENT):
        return RuleViolationError(details or "Операция невозможна")
    if code == grpc.StatusCode.UNAVAILABLE:
        return UpstreamUnavailableError(UNAVAILABLE_MESSAGE)
    if code == grpc.StatusCode.DEADLINE_EXCEEDED:
        return UpstreamTimeoutError(TIMEOUT_MESSAGE)
    return UpstreamError(f"Ошибка сервиса доставки: {code.name}")


class ChatSession:
    """Открытый чат: send() пишет в поток, async for — читает ответы из встречного потока."""

    def __init__(self, call):
        self._call = call

    async def send(self, text: str) -> None:
        await self._call.write(pb.ChatMessage(text=text))

    async def close(self) -> None:
        """Больше писать не будем; сервер закроет свою сторону потока."""
        await self._call.done_writing()

    def cancel(self) -> None:
        self._call.cancel()

    async def __aiter__(self) -> AsyncIterator[ChatEntry]:
        try:
            async for message in self._call:
                yield ChatEntry(
                    delivery_id=message.delivery_id,
                    sender_id=message.sender_id,
                    sender_role=pb.ChatRole.Name(message.sender_role).removeprefix("CHAT_ROLE_").lower(),
                    text=message.text,
                    sent_at=message.sent_at.ToDatetime(),
                )
        except grpc.RpcError as error:
            if error.code() != grpc.StatusCode.CANCELLED:
                raise translate_rpc_error(error) from None


class GrpcDeliveryGateway(DeliveryGateway):

    def __init__(
        self,
        target: str,
        timeout: float = 3.0,
        read_retries: int = 2,
        breaker: CircuitBreaker | None = None,
    ):
        self.target = target
        self.timeout = timeout
        self.read_retries = read_retries
        self.breaker = breaker or CircuitBreaker(failure_threshold=3, reset_seconds=15)
        self._channel: grpc.aio.Channel | None = None
        self._stub: pb_grpc.DeliveryServiceStub | None = None

    @classmethod
    def from_settings(cls) -> "GrpcDeliveryGateway":
        return cls(
            target=settings.DELIVERY_GRPC_TARGET,
            timeout=settings.DELIVERY_GRPC_TIMEOUT,
            read_retries=settings.DELIVERY_GRPC_READ_RETRIES,
            breaker=CircuitBreaker(settings.DELIVERY_BREAKER_FAILURES, settings.DELIVERY_BREAKER_RESET_SECONDS),
        )

    @property
    def stub(self) -> pb_grpc.DeliveryServiceStub:
        # Канал создаётся при первом вызове — уже внутри event loop, к которому он привязан.
        # Само подключение тоже ленивое: gRPC установит его при первом запросе.
        if self._stub is None:
            self._channel = grpc.aio.insecure_channel(
                self.target,
                options=[
                    # Пинги по долгоживущим потокам (трекинг, чат), чтобы обрыв обнаружился быстро.
                    ("grpc.keepalive_time_ms", 30_000),
                    ("grpc.keepalive_timeout_ms", 10_000),
                ],
            )
            self._stub = pb_grpc.DeliveryServiceStub(self._channel)
        return self._stub

    async def close(self) -> None:
        if self._channel is not None:
            await self._channel.close()
            self._channel = self._stub = None

    # --- DeliveryGateway ---

    async def assign_courier(self, order_id: int, courier_id: int) -> Delivery:
        response = await self._call("AssignCourier", pb.AssignCourierRequest(order_id=order_id, courier_id=courier_id))
        return Delivery(id=response.delivery_id, order_id=order_id, courier_id=courier_id,
                        status=state_from_pb(response.state))

    async def start_route(self, delivery_id: int) -> Delivery:
        return delivery_from_pb(await self._call("StartRoute", pb.StartRouteRequest(delivery_id=delivery_id)))

    async def complete_delivery(self, delivery_id: int) -> str:
        response = await self._call("CompleteDelivery", pb.CompleteDeliveryRequest(delivery_id=delivery_id))
        return state_from_pb(response.state)

    async def get_delivery(self, delivery_id: int) -> Delivery:
        response = await self._call("GetDelivery", pb.GetDeliveryRequest(delivery_id=delivery_id), idempotent=True)
        return delivery_from_pb(response.delivery)

    async def get_by_order(self, order_id: int) -> Delivery:
        response = await self._call("GetDelivery", pb.GetDeliveryRequest(order_id=order_id), idempotent=True)
        return delivery_from_pb(response.delivery)

    async def list_by_courier(self, courier_id: int) -> list[Delivery]:
        response = await self._call(
            "ListCourierDeliveries", pb.ListCourierDeliveriesRequest(courier_id=courier_id), idempotent=True
        )
        return [delivery_from_pb(d) for d in response.deliveries]

    # --- потоковые методы (используют консольные клиенты scripts/) ---

    async def track(self, delivery_id: int, simulate: bool = False) -> AsyncIterator[TrackedStatus]:
        """Server streaming: статусы приходят по мере изменения, пока доставка не завершится."""
        self._ensure_allowed()
        # Без deadline: поток живёт, пока идёт доставка.
        call = self.stub.TrackDelivery(pb.TrackDeliveryRequest(delivery_id=delivery_id, simulate=simulate))
        try:
            async for update in call:
                self.breaker.record_success()
                yield TrackedStatus(
                    delivery_id=update.delivery_id,
                    status=state_from_pb(update.state),
                    description=update.description,
                    changed_at=update.changed_at.ToDatetime(),
                )
        except grpc.RpcError as error:
            raise self._failed(error) from None
        finally:
            call.cancel()  # если читатель прервал цикл раньше — закрываем поток на сервере

    async def open_chat(self, delivery_id: int, sender_id: int) -> ChatSession:
        """Bidirectional streaming: первое сообщение представляет участника чата."""
        self._ensure_allowed()
        call = self.stub.ChatWithCourier()
        try:
            await call.write(pb.ChatMessage(delivery_id=delivery_id, sender_id=sender_id))
        except grpc.RpcError as error:
            raise self._failed(error) from None
        except asyncio.InvalidStateError:
            # Сервер уже закрыл поток (например, отказал в доступе) — причину скажет код статуса.
            raise translate_rpc_error(await _status_as_error(call)) from None
        return ChatSession(call)

    # --- общая часть unary-вызовов ---

    async def _call(self, method: str, request, idempotent: bool = False):
        attempts = 1 + (self.read_retries if idempotent else 0)
        self._ensure_allowed()
        for attempt in range(attempts):
            try:
                response = await getattr(self.stub, method)(request, timeout=self.timeout)
            except grpc.RpcError as error:
                if error.code() != grpc.StatusCode.UNAVAILABLE or attempt + 1 == attempts:
                    # Размыкатель считает логические вызовы, а не попытки: один
                    # запрос с двумя повторами — один сбой, а не три.
                    raise self._failed(error) from None
                pause = RETRY_PAUSE * 2 ** attempt
                logger.warning("%s: сервис доставки недоступен, повтор %s через %.1f с", method, attempt + 1, pause)
                await asyncio.sleep(pause)
                continue
            self.breaker.record_success()
            return response

    def _ensure_allowed(self) -> None:
        if not self.breaker.allow():
            raise UpstreamUnavailableError(UNAVAILABLE_MESSAGE, retry_after=self.breaker.retry_after())

    def _failed(self, error: grpc.RpcError) -> Exception:
        if error.code() in NETWORK_FAILURES:
            self.breaker.record_failure()
            logger.warning("Сервис доставки (%s): %s", self.target, error.code().name)
        else:
            # NOT_FOUND и т. п. — сервис жив и ответил, это не сбой связи.
            self.breaker.record_success()
        return translate_rpc_error(error)


class _StatusError(grpc.RpcError):
    def __init__(self, code, details):
        self._code, self._details = code, details

    def code(self):
        return self._code

    def details(self):
        return self._details


async def _status_as_error(call) -> grpc.RpcError:
    return _StatusError(await call.code(), await call.details())
