"""
gRPC-обёртка микросервиса: переводит protobuf-сообщения в вызовы DeliveryLogic и обратно.

Здесь нет бизнес-правил: servicer играет ту же роль, что router.py в монолите.
    * запрос protobuf -> аргументы логики;
    * результат логики -> ответ protobuf;
    * доменная ошибка -> код статуса gRPC (как translate_domain_errors переводит её в HTTP-код).

| Доменная ошибка           | Код gRPC            | Что монолит отдаст по HTTP |
|---------------------------|---------------------|----------------------------|
| NotFoundError             | NOT_FOUND           | 404                        |
| ForbiddenError            | PERMISSION_DENIED   | 403                        |
| RuleViolationError        | FAILED_PRECONDITION | 400                        |
| некорректный запрос       | INVALID_ARGUMENT    | 400                        |
| любая другая ошибка       | INTERNAL            | 502                        |
"""
import asyncio
import functools
import logging
import time

import grpc
from google.protobuf.timestamp_pb2 import Timestamp

from app.core.config import settings
from app.entities import Delivery
from app.entities.errors import DomainError, ForbiddenError, NotFoundError, RuleViolationError
from delivery_contract import delivery_pb2 as pb
from delivery_contract import delivery_pb2_grpc as pb_grpc
from delivery_service.chat import ROLE_COURIER, ROLE_CUSTOMER, ChatLine, offline_notice
from delivery_service.logic import STATUS_DESCRIPTIONS
from delivery_service.runtime import DeliveryRuntime

logger = logging.getLogger("delivery_service")

GRPC_CODES: dict[type[DomainError], grpc.StatusCode] = {
    NotFoundError: grpc.StatusCode.NOT_FOUND,
    ForbiddenError: grpc.StatusCode.PERMISSION_DENIED,
    RuleViolationError: grpc.StatusCode.FAILED_PRECONDITION,
}

CHAT_ROLES = {
    ROLE_CUSTOMER: pb.CHAT_ROLE_CUSTOMER,
    ROLE_COURIER: pb.CHAT_ROLE_COURIER,
}


class InvalidRequest(Exception):
    """Запрос не прошёл проверку формата (например, id <= 0)."""


# --- преобразования сущность <-> protobuf ---

def state_to_pb(status: str) -> int:
    """'on_the_way' -> DELIVERY_STATE_ON_THE_WAY. Имена enum совпадают со статусами сущности."""
    return pb.DeliveryState.Value(f"DELIVERY_STATE_{status.upper()}")


def delivery_to_pb(delivery: Delivery) -> pb.Delivery:
    return pb.Delivery(
        id=delivery.id,
        order_id=delivery.order_id,
        courier_id=delivery.courier_id or 0,
        customer_id=delivery.customer_id or 0,
        state=state_to_pb(delivery.status),
    )


def status_to_pb(delivery: Delivery) -> pb.DeliveryStatus:
    changed_at = Timestamp()
    changed_at.GetCurrentTime()
    return pb.DeliveryStatus(
        delivery_id=delivery.id,
        state=state_to_pb(delivery.status),
        description=STATUS_DESCRIPTIONS.get(delivery.status, delivery.status),
        changed_at=changed_at,
    )


def chat_to_pb(line: ChatLine) -> pb.ChatMessage:
    sent_at = Timestamp()
    sent_at.FromDatetime(line.sent_at)
    return pb.ChatMessage(
        delivery_id=line.delivery_id,
        sender_id=line.sender_id,
        text=line.text,
        sender_role=CHAT_ROLES.get(line.sender_role, pb.CHAT_ROLE_SYSTEM),
        sent_at=sent_at,
    )


def positive(value: int, name: str) -> int:
    if value <= 0:
        raise InvalidRequest(f"{name} должен быть положительным числом")
    return value


async def abort_with(context: grpc.aio.ServicerContext, error: Exception) -> None:
    """Доменная ошибка -> код gRPC. context.abort сам бросает исключение и завершает вызов."""
    if isinstance(error, InvalidRequest):
        await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(error))
    if isinstance(error, DomainError):
        code = next((c for t, c in GRPC_CODES.items() if isinstance(error, t)), grpc.StatusCode.FAILED_PRECONDITION)
        await context.abort(code, error.message)
    logger.exception("Внутренняя ошибка сервиса доставки")
    await context.abort(grpc.StatusCode.INTERNAL, "Внутренняя ошибка сервиса доставки")


def unary(method):
    """Журнал вызова (метод, итог, время) и перевод ошибок в коды gRPC для unary-методов."""

    @functools.wraps(method)
    async def wrapper(self, request, context):
        started = time.perf_counter()
        fields = " ".join(f"{f.name}={v}" for f, v in request.ListFields())
        try:
            response = await method(self, request, context)
        except (DomainError, InvalidRequest) as error:
            logger.info("%s(%s) -> %s: %s (%.0f мс)", method.__name__, fields,
                        _code_name(error), error, (time.perf_counter() - started) * 1000)
            await abort_with(context, error)
        except Exception as error:  # noqa: BLE001 — любую неожиданную ошибку превращаем в INTERNAL
            await abort_with(context, error)
        logger.info("%s(%s) -> OK (%.0f мс)", method.__name__, fields, (time.perf_counter() - started) * 1000)
        return response

    return wrapper


def _code_name(error: Exception) -> str:
    if isinstance(error, InvalidRequest):
        return "INVALID_ARGUMENT"
    return next((c.name for t, c in GRPC_CODES.items() if isinstance(error, t)), "FAILED_PRECONDITION")


class DeliveryServicer(pb_grpc.DeliveryServiceServicer):

    def __init__(self, runtime: DeliveryRuntime):
        self.runtime = runtime

    # --- unary ---

    @unary
    async def AssignCourier(self, request, context):
        async with self.runtime.logic() as logic:
            delivery = await logic.assign_courier(positive(request.order_id, "order_id"),
                                                  positive(request.courier_id, "courier_id"))
        return pb.AssignCourierResponse(delivery_id=delivery.id, state=state_to_pb(delivery.status))

    @unary
    async def StartRoute(self, request, context):
        async with self.runtime.logic() as logic:
            delivery = await logic.start_route(positive(request.delivery_id, "delivery_id"))
        return delivery_to_pb(delivery)

    @unary
    async def CompleteDelivery(self, request, context):
        async with self.runtime.logic() as logic:
            delivery = await logic.complete_delivery(positive(request.delivery_id, "delivery_id"))
        return pb.CompleteDeliveryResponse(state=state_to_pb(delivery.status))

    @unary
    async def GetDelivery(self, request, context):
        key = request.WhichOneof("key")
        async with self.runtime.logic() as logic:
            if key == "delivery_id":
                delivery = await logic.get_delivery(positive(request.delivery_id, "delivery_id"))
            elif key == "order_id":
                delivery = await logic.get_by_order(positive(request.order_id, "order_id"))
            else:
                raise InvalidRequest("Укажите delivery_id или order_id")
        return pb.GetDeliveryResponse(delivery=delivery_to_pb(delivery))

    @unary
    async def ListCourierDeliveries(self, request, context):
        async with self.runtime.logic() as logic:
            deliveries = await logic.list_by_courier(positive(request.courier_id, "courier_id"))
        return pb.ListCourierDeliveriesResponse(deliveries=[delivery_to_pb(d) for d in deliveries])

    # --- server streaming ---

    async def TrackDelivery(self, request, context):
        """Асинхронный генератор: каждый yield — отдельное сообщение в поток клиента."""
        logger.info("TrackDelivery(delivery_id=%s simulate=%s) — поток открыт", request.delivery_id, request.simulate)
        sent = 0
        try:
            async with self.runtime.logic() as logic:
                async for delivery in logic.track(positive(request.delivery_id, "delivery_id"),
                                                  request.simulate, settings.DELIVERY_TRACK_STEP_SECONDS):
                    sent += 1
                    logger.info("TrackDelivery(delivery_id=%s) -> %s", delivery.id, delivery.status)
                    yield status_to_pb(delivery)
        except (DomainError, InvalidRequest) as error:
            await abort_with(context, error)
        finally:
            logger.info("TrackDelivery(delivery_id=%s) — поток закрыт, отправлено статусов: %s",
                        request.delivery_id, sent)

    # --- bidirectional streaming ---

    async def ChatWithCourier(self, request_iterator, context):
        """
        Два независимых направления в одном вызове:
          * задача reader читает сообщения клиента и раскладывает их по комнате;
          * сам генератор отправляет клиенту то, что пришло в его очередь.
        Первое сообщение потока представляет участника (delivery_id + sender_id).
        """
        first = await anext(aiter(request_iterator), None)
        if first is None:
            return
        try:
            delivery_id = positive(first.delivery_id, "delivery_id")
            async with self.runtime.logic() as logic:
                role = await logic.chat_role(delivery_id, positive(first.sender_id, "sender_id"))
        except (DomainError, InvalidRequest) as error:
            logger.info("Chat(delivery_id=%s): отказ пользователю #%s — %s", first.delivery_id, first.sender_id, error)
            await abort_with(context, error)

        rooms = self.runtime.rooms
        member, history, others_online = rooms.join(delivery_id, first.sender_id, role)
        logger.info("Chat(delivery_id=%s): подключился %s #%s", delivery_id, role, first.sender_id)

        async def reader():
            if first.text.strip():
                rooms.post(delivery_id, member, first.text.strip())
            async for message in request_iterator:
                if message.text.strip():
                    rooms.post(delivery_id, member, message.text.strip())
                    logger.info("Chat(delivery_id=%s): %s #%s: %s", delivery_id, role, member.user_id, message.text)
            # Клиент закончил писать (done_writing / Ctrl+C) — сигнал генератору завершиться.
            member.inbox.put_nowait(None)

        reading = asyncio.create_task(reader())
        try:
            for line in history:
                yield chat_to_pb(line)
            if not others_online:
                yield chat_to_pb(offline_notice(delivery_id, role))
            while True:
                line = await member.inbox.get()
                if line is None:
                    break
                yield chat_to_pb(line)
        finally:
            reading.cancel()
            rooms.leave(delivery_id, member)
            logger.info("Chat(delivery_id=%s): отключился %s #%s", delivery_id, role, member.user_id)
