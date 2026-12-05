from google.protobuf import timestamp_pb2 as _timestamp_pb2
from google.protobuf.internal import containers as _containers
from google.protobuf.internal import enum_type_wrapper as _enum_type_wrapper
from google.protobuf import descriptor as _descriptor
from google.protobuf import message as _message
from typing import ClassVar as _ClassVar, Iterable as _Iterable, Mapping as _Mapping, Optional as _Optional, Union as _Union

DESCRIPTOR: _descriptor.FileDescriptor

class DeliveryState(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    DELIVERY_STATE_UNSPECIFIED: _ClassVar[DeliveryState]
    DELIVERY_STATE_PENDING: _ClassVar[DeliveryState]
    DELIVERY_STATE_IN_PROGRESS: _ClassVar[DeliveryState]
    DELIVERY_STATE_ON_THE_WAY: _ClassVar[DeliveryState]
    DELIVERY_STATE_COMPLETED: _ClassVar[DeliveryState]
    DELIVERY_STATE_CANCELLED: _ClassVar[DeliveryState]

class ChatRole(int, metaclass=_enum_type_wrapper.EnumTypeWrapper):
    __slots__ = ()
    CHAT_ROLE_UNSPECIFIED: _ClassVar[ChatRole]
    CHAT_ROLE_CUSTOMER: _ClassVar[ChatRole]
    CHAT_ROLE_COURIER: _ClassVar[ChatRole]
    CHAT_ROLE_SYSTEM: _ClassVar[ChatRole]
DELIVERY_STATE_UNSPECIFIED: DeliveryState
DELIVERY_STATE_PENDING: DeliveryState
DELIVERY_STATE_IN_PROGRESS: DeliveryState
DELIVERY_STATE_ON_THE_WAY: DeliveryState
DELIVERY_STATE_COMPLETED: DeliveryState
DELIVERY_STATE_CANCELLED: DeliveryState
CHAT_ROLE_UNSPECIFIED: ChatRole
CHAT_ROLE_CUSTOMER: ChatRole
CHAT_ROLE_COURIER: ChatRole
CHAT_ROLE_SYSTEM: ChatRole

class Delivery(_message.Message):
    __slots__ = ("id", "order_id", "courier_id", "customer_id", "state")
    ID_FIELD_NUMBER: _ClassVar[int]
    ORDER_ID_FIELD_NUMBER: _ClassVar[int]
    COURIER_ID_FIELD_NUMBER: _ClassVar[int]
    CUSTOMER_ID_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    id: int
    order_id: int
    courier_id: int
    customer_id: int
    state: DeliveryState
    def __init__(self, id: _Optional[int] = ..., order_id: _Optional[int] = ..., courier_id: _Optional[int] = ..., customer_id: _Optional[int] = ..., state: _Optional[_Union[DeliveryState, str]] = ...) -> None: ...

class AssignCourierRequest(_message.Message):
    __slots__ = ("order_id", "courier_id")
    ORDER_ID_FIELD_NUMBER: _ClassVar[int]
    COURIER_ID_FIELD_NUMBER: _ClassVar[int]
    order_id: int
    courier_id: int
    def __init__(self, order_id: _Optional[int] = ..., courier_id: _Optional[int] = ...) -> None: ...

class AssignCourierResponse(_message.Message):
    __slots__ = ("delivery_id", "state")
    DELIVERY_ID_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    delivery_id: int
    state: DeliveryState
    def __init__(self, delivery_id: _Optional[int] = ..., state: _Optional[_Union[DeliveryState, str]] = ...) -> None: ...

class StartRouteRequest(_message.Message):
    __slots__ = ("delivery_id",)
    DELIVERY_ID_FIELD_NUMBER: _ClassVar[int]
    delivery_id: int
    def __init__(self, delivery_id: _Optional[int] = ...) -> None: ...

class CompleteDeliveryRequest(_message.Message):
    __slots__ = ("delivery_id",)
    DELIVERY_ID_FIELD_NUMBER: _ClassVar[int]
    delivery_id: int
    def __init__(self, delivery_id: _Optional[int] = ...) -> None: ...

class CompleteDeliveryResponse(_message.Message):
    __slots__ = ("state",)
    STATE_FIELD_NUMBER: _ClassVar[int]
    state: DeliveryState
    def __init__(self, state: _Optional[_Union[DeliveryState, str]] = ...) -> None: ...

class GetDeliveryRequest(_message.Message):
    __slots__ = ("delivery_id", "order_id")
    DELIVERY_ID_FIELD_NUMBER: _ClassVar[int]
    ORDER_ID_FIELD_NUMBER: _ClassVar[int]
    delivery_id: int
    order_id: int
    def __init__(self, delivery_id: _Optional[int] = ..., order_id: _Optional[int] = ...) -> None: ...

class GetDeliveryResponse(_message.Message):
    __slots__ = ("delivery",)
    DELIVERY_FIELD_NUMBER: _ClassVar[int]
    delivery: Delivery
    def __init__(self, delivery: _Optional[_Union[Delivery, _Mapping]] = ...) -> None: ...

class ListCourierDeliveriesRequest(_message.Message):
    __slots__ = ("courier_id",)
    COURIER_ID_FIELD_NUMBER: _ClassVar[int]
    courier_id: int
    def __init__(self, courier_id: _Optional[int] = ...) -> None: ...

class ListCourierDeliveriesResponse(_message.Message):
    __slots__ = ("deliveries",)
    DELIVERIES_FIELD_NUMBER: _ClassVar[int]
    deliveries: _containers.RepeatedCompositeFieldContainer[Delivery]
    def __init__(self, deliveries: _Optional[_Iterable[_Union[Delivery, _Mapping]]] = ...) -> None: ...

class TrackDeliveryRequest(_message.Message):
    __slots__ = ("delivery_id", "simulate")
    DELIVERY_ID_FIELD_NUMBER: _ClassVar[int]
    SIMULATE_FIELD_NUMBER: _ClassVar[int]
    delivery_id: int
    simulate: bool
    def __init__(self, delivery_id: _Optional[int] = ..., simulate: bool = ...) -> None: ...

class DeliveryStatus(_message.Message):
    __slots__ = ("delivery_id", "state", "description", "changed_at")
    DELIVERY_ID_FIELD_NUMBER: _ClassVar[int]
    STATE_FIELD_NUMBER: _ClassVar[int]
    DESCRIPTION_FIELD_NUMBER: _ClassVar[int]
    CHANGED_AT_FIELD_NUMBER: _ClassVar[int]
    delivery_id: int
    state: DeliveryState
    description: str
    changed_at: _timestamp_pb2.Timestamp
    def __init__(self, delivery_id: _Optional[int] = ..., state: _Optional[_Union[DeliveryState, str]] = ..., description: _Optional[str] = ..., changed_at: _Optional[_Union[_timestamp_pb2.Timestamp, _Mapping]] = ...) -> None: ...

class ChatMessage(_message.Message):
    __slots__ = ("delivery_id", "sender_id", "text", "sender_role", "sent_at")
    DELIVERY_ID_FIELD_NUMBER: _ClassVar[int]
    SENDER_ID_FIELD_NUMBER: _ClassVar[int]
    TEXT_FIELD_NUMBER: _ClassVar[int]
    SENDER_ROLE_FIELD_NUMBER: _ClassVar[int]
    SENT_AT_FIELD_NUMBER: _ClassVar[int]
    delivery_id: int
    sender_id: int
    text: str
    sender_role: ChatRole
    sent_at: _timestamp_pb2.Timestamp
    def __init__(self, delivery_id: _Optional[int] = ..., sender_id: _Optional[int] = ..., text: _Optional[str] = ..., sender_role: _Optional[_Union[ChatRole, str]] = ..., sent_at: _Optional[_Union[_timestamp_pb2.Timestamp, _Mapping]] = ...) -> None: ...
