"""
Микросервис доставки — точка входа, как в методичке ЛР № 6:

    python delivery_server.py

То же, что `python -m delivery_service`. Сам сервер — в пакете delivery_service/.
"""
from delivery_service.server import main

if __name__ == "__main__":
    main()
