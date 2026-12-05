"""
Микросервис доставки (ЛР № 6) — модуль delivery, вынесенный из монолита.

Отдельный процесс с gRPC-сервером. Монолит обращается к нему через
app/modules/delivery/grpc_client.py по контракту proto/delivery.proto.

    logic.py      — бизнес-правила доставки (без gRPC)
    repository.py — таблица deliveries (теперь ею владеет сервис)
    servicer.py   — gRPC <-> логика, доменные ошибки -> коды gRPC
    tracking.py   — рассылка статусов для TrackDelivery (server streaming)
    chat.py       — комнаты чата для ChatWithCourier (bidirectional streaming)
    server.py     — запуск: python -m delivery_service
"""
