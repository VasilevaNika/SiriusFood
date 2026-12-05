# Сириус.Еда

Учебный проект системы заказа еды для кампуса. Покупатель открывает меню, оформляет заказ и получает обновления статуса. Кухня подтверждает заказ, а курьер отмечает этапы доставки.

## Архитектура

- **FastAPI, PostgreSQL и Alembic** — REST API, роли пользователей, заказы, промокоды и баллы.
- **RabbitMQ** — асинхронная обработка событий заказов. Transactional Outbox сохраняет события вместе с заказом, Inbox защищает от повторной обработки.
- **Redis и Celery** — кеш меню, сигналы для WebSocket и фоновые задачи.
- **gRPC** — взаимодействие API с сервисом доставки.
- **Next.js** — публичная витрина с серверным рендерингом и обновлением кеша.
- **Prometheus, Grafana и Jaeger** — метрики и трассировка заказов. Тесты проверяют работу с PostgreSQL и контракт событий.

## Запуск на Windows

Нужны Docker Desktop, Python 3.12 для генерации локального ключа и Node.js для витрины. Из корня репозитория в PowerShell:

```powershell
if (!(Test-Path .env)) {
    $key = py -3.12 -c "import secrets; print(secrets.token_hex(32))"
    if ($LASTEXITCODE -ne 0 -or $key.Length -ne 64) { throw "Не удалось создать SECRET_KEY" }
    (Get-Content .env.example -Raw).Replace('SECRET_KEY=', "SECRET_KEY=$key").Replace('DEBUG=False', 'DEBUG=True').Replace('["https://sirius-food.ru"]', '["http://localhost:3000"]') | Set-Content -Encoding utf8 .env
}
docker compose up -d --build --wait
docker compose exec -T api python -m scripts.seed_menu
```

[Swagger](http://127.0.0.1:8010/docs) · [Трекинг заказа](http://127.0.0.1:8010/tracking) · [RabbitMQ](http://127.0.0.1:15673)

В отдельном терминале:

```powershell
cd frontend
npm ci
npm run dev
```

Открой [витрину](http://localhost:3000/menu). Для сравнения способов рендеринга есть [клиентский каталог](http://localhost:3000/menu-csr). Для запуска Grafana и Jaeger из корня проекта задай `$env:OTEL_EXPORTER_OTLP_ENDPOINT = "http://jaeger:4317"` и выполни `docker compose --profile observability up -d --wait`.

## Тесты

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

Для теста с временной PostgreSQL запусти Docker Desktop, задай `$env:RUN_POSTGRES_INTEGRATION = "1"` и выполни `python -m pytest tests/integration -v` в активированном окружении. GitHub Actions проверяет тесты при изменениях в репозитории.
