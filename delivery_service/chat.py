"""
Комнаты чата «покупатель ↔ курьер» для ChatWithCourier (bidirectional streaming).

Одна комната — одна доставка. Каждый открытый поток ChatWithCourier — участник
комнаты со своей очередью входящих сообщений. Сообщение участника кладётся в
очереди всех остальных, а сервер отправляет их в соответствующие потоки.
Последние HISTORY_SIZE сообщений комнаты хранятся, чтобы подключившийся позже
увидел, что ему писали, пока его не было.

Как и StatusHub, комнаты живут в памяти процесса; очереди пополняются через
loop.call_soon_threadsafe.
"""
import asyncio
import itertools
import threading
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone

HISTORY_SIZE = 50

ROLE_CUSTOMER = "customer"
ROLE_COURIER = "courier"
ROLE_SYSTEM = "system"


@dataclass(frozen=True)
class ChatLine:
    delivery_id: int
    sender_id: int
    sender_role: str
    text: str
    sent_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


@dataclass(eq=False)
class Participant:
    user_id: int
    role: str
    loop: asyncio.AbstractEventLoop
    inbox: asyncio.Queue
    key: int = field(default_factory=itertools.count().__next__)

    def deliver(self, line: ChatLine) -> None:
        if not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self.inbox.put_nowait, line)


class ChatRooms:

    def __init__(self):
        self._lock = threading.Lock()
        self._members: dict[int, list[Participant]] = {}
        self._history: dict[int, deque[ChatLine]] = {}

    def join(self, delivery_id: int, user_id: int, role: str) -> tuple[Participant, list[ChatLine], bool]:
        """
        Входит в комнату. Возвращает участника, историю сообщений и признак,
        есть ли в комнате собеседник с другой ролью.
        """
        member = Participant(user_id, role, asyncio.get_running_loop(), asyncio.Queue())
        with self._lock:
            members = self._members.setdefault(delivery_id, [])
            others_online = any(m.role != role for m in members)
            members.append(member)
            history = list(self._history.get(delivery_id, ()))
        if others_online:
            self._broadcast(delivery_id, self._system(delivery_id, f"{_title(role)} подключился к чату"), exclude=member)
        return member, history, others_online

    def leave(self, delivery_id: int, member: Participant) -> None:
        with self._lock:
            members = self._members.get(delivery_id, [])
            if member in members:
                members.remove(member)
            if not members:
                self._members.pop(delivery_id, None)
        self._broadcast(delivery_id, self._system(delivery_id, f"{_title(member.role)} вышел из чата"), exclude=member)

    def post(self, delivery_id: int, member: Participant, text: str) -> ChatLine:
        """Сообщение участника: в историю и всем остальным участникам комнаты."""
        line = ChatLine(delivery_id, member.user_id, member.role, text)
        with self._lock:
            self._history.setdefault(delivery_id, deque(maxlen=HISTORY_SIZE)).append(line)
        self._broadcast(delivery_id, line, exclude=member)
        return line

    def online(self, delivery_id: int) -> list[str]:
        with self._lock:
            return [m.role for m in self._members.get(delivery_id, [])]

    def _broadcast(self, delivery_id: int, line: ChatLine, exclude: Participant) -> None:
        with self._lock:
            targets = [m for m in self._members.get(delivery_id, []) if m is not exclude]
        for target in targets:
            target.deliver(line)

    @staticmethod
    def _system(delivery_id: int, text: str) -> ChatLine:
        return ChatLine(delivery_id, 0, ROLE_SYSTEM, text)


def _title(role: str) -> str:
    return "Курьер" if role == ROLE_COURIER else "Покупатель"


def offline_notice(delivery_id: int, role: str) -> ChatLine:
    """Подсказка, если собеседника пока нет: сообщения сохранятся в истории."""
    other = "Покупатель" if role == ROLE_COURIER else "Курьер"
    return ChatLine(delivery_id, 0, ROLE_SYSTEM,
                    f"{other} пока не в чате. Сообщения сохранятся, он увидит их при подключении")
