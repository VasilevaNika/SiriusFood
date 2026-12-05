"""
Архитектурные тесты: проверяют правило зависимостей Clean Architecture
по исходному коду (через разбор AST), а не по договорённости.
"""
import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "app"
SERVICE_DIR = ROOT / "delivery_service"
MODULES = ["orders", "users", "menu", "delivery", "auth"]
# redis (ЛР № 4) и celery (ЛР № 5) — тоже инфраструктура: кеш живёт в репозитории,
# фоновые задачи ставятся через интерфейс, а не прямым импортом Celery.
FORBIDDEN_IN_BUSINESS_LAYER = (
    "fastapi",
    "sqlalchemy",
    "starlette",
    "redis",
    "celery",
    "app.models",
    "app.database",
    "app.core.redis",
    # gRPC (ЛР № 6) — сетевая деталь: сервис монолита работает с DeliveryGateway.
    "grpc",
    "delivery_contract",
    "delivery_service",
)


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def violations(path: Path) -> list[str]:
    return [
        name
        for name in imported_modules(path)
        if any(name == bad or name.startswith(bad + ".") for bad in FORBIDDEN_IN_BUSINESS_LAYER)
    ]


@pytest.mark.parametrize("module", MODULES)
def test_each_module_has_three_layers(module):
    for layer in ("router.py", "service.py", "repository.py"):
        assert (APP_DIR / "modules" / module / layer).exists()


@pytest.mark.parametrize("module", MODULES)
def test_service_does_not_import_frameworks(module):
    assert violations(APP_DIR / "modules" / module / "service.py") == []


def test_entities_do_not_import_frameworks():
    for path in (APP_DIR / "entities").glob("*.py"):
        assert violations(path) == [], path.name


@pytest.mark.parametrize("module", MODULES)
def test_router_does_not_touch_database_directly(module):
    imports = imported_modules(APP_DIR / "modules" / module / "router.py")
    assert "app.models" not in imports
    assert "sqlalchemy.orm" not in imports


@pytest.mark.parametrize("module", MODULES)
def test_router_does_not_use_cache_directly(module):
    """Кеш — деталь репозитория: роутер о Redis не знает."""
    imports = imported_modules(APP_DIR / "modules" / module / "router.py")
    assert not any(name.startswith(("redis", "app.core.redis")) for name in imports)
    assert "app.modules.menu.cache" not in imports


# --- ЛР № 6: монолит и микросервис доставки ---

def app_files_importing(prefixes: tuple[str, ...]) -> set[str]:
    found = set()
    for path in APP_DIR.rglob("*.py"):
        if any(name == p or name.startswith(p + ".") for name in imported_modules(path) for p in prefixes):
            found.add(path.relative_to(APP_DIR).as_posix())
    return found


def test_only_grpc_client_knows_about_grpc():
    """gRPC и сгенерированный код в монолите видит только адаптер (и сборка приложения)."""
    assert app_files_importing(("grpc", "delivery_contract")) == {"modules/delivery/grpc_client.py"}


def test_monolith_imports_microservice_only_for_rollback():
    """Код микросервиса монолит загружает только в режиме отката DELIVERY_MODE=monolith."""
    assert app_files_importing(("delivery_service",)) == {"modules/delivery/local_gateway.py"}


def test_monolith_no_longer_touches_deliveries_table():
    for path in (APP_DIR / "modules").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "models.Delivery" not in source, path


def test_microservice_does_not_depend_on_monolith_web_layer():
    for path in SERVICE_DIR.glob("*.py"):
        for name in imported_modules(path):
            assert not name.startswith(("fastapi", "starlette", "app.modules", "app.api", "app.main")), (path.name, name)


def test_microservice_logic_knows_nothing_about_grpc_or_database():
    """Бизнес-правила доставки не зависят ни от транспорта, ни от СУБД."""
    imports = imported_modules(SERVICE_DIR / "logic.py")
    assert not any(name.startswith(("grpc", "delivery_contract", "sqlalchemy", "app.models", "app.database"))
                   for name in imports)
