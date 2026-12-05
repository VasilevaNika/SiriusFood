"""
Транспортный слой модуля menu.
"""
from fastapi import APIRouter, Depends, HTTPException

from app.api.errors import translate_domain_errors
from app.core.dependencies import require_role
from app.entities import Role, User
from app.modules.menu.dependencies import get_menu_service
from app.modules.menu.service import MenuService
from app.schemas import (
    CategoryCreate,
    CategoryMenuResponse,
    CategoryResponse,
    MenuItemCreate,
    MenuItemResponse,
    MenuItemUpdate,
)

router = APIRouter()

MIN_NAME_LENGTH = 2

# Менять меню могут только повар и администратор.
menu_editor = require_role(Role.COOK, Role.ADMIN)


@router.get("/items", response_model=list[MenuItemResponse])
def list_menu_items(service: MenuService = Depends(get_menu_service)):
    """Меню открыто всем, в том числе без входа."""
    return service.list_items()


@router.post("/items")
def create_menu_item(
    payload: MenuItemCreate,
    current_user: User = Depends(menu_editor),
    service: MenuService = Depends(get_menu_service),
):
    # Техническая валидация полей запроса.
    if payload.price <= 0:
        raise HTTPException(status_code=400, detail="Цена должна быть положительной")
    if len(payload.name) < MIN_NAME_LENGTH:
        raise HTTPException(status_code=400, detail="Название блюда слишком короткое")

    with translate_domain_errors():
        item_id = service.create_item(
            name=payload.name, price=payload.price, category_id=payload.category_id
        )

    return {"status": "success", "item_id": item_id}


@router.patch("/items/{item_id}")
def update_menu_item(
    item_id: int,
    payload: MenuItemUpdate,
    current_user: User = Depends(menu_editor),
    service: MenuService = Depends(get_menu_service),
):
    # Положительность новой цены проверяет сущность MenuItem.change_price:
    # как и в исходной версии, сначала выясняется, существует ли блюдо (404).
    with translate_domain_errors():
        updated_id = service.update_item(
            item_id,
            name=payload.name,
            price=payload.price,
            is_available=payload.is_available,
            category_id=payload.category_id,
        )

    return {"status": "success", "item_id": updated_id}


@router.get("/categories", response_model=list[CategoryResponse])
def list_categories(service: MenuService = Depends(get_menu_service)):
    return service.list_categories()


@router.get("/categories/{category_id}", response_model=CategoryMenuResponse)
def get_category(category_id: int, service: MenuService = Depends(get_menu_service)):
    """Категория и её блюда. Открыто всем, как и меню."""
    with translate_domain_errors():
        category_menu = service.get_category_menu(category_id)
    return CategoryMenuResponse(
        id=category_menu.category.id,
        name=category_menu.category.name,
        items=[MenuItemResponse.model_validate(item) for item in category_menu.items],
    )


@router.post("/categories")
def create_category(
    payload: CategoryCreate,
    current_user: User = Depends(menu_editor),
    service: MenuService = Depends(get_menu_service),
):
    with translate_domain_errors():
        category_id = service.create_category(payload.name)
    return {"status": "success", "category_id": category_id}


@router.get("/items/{item_id}", response_model=MenuItemResponse)
def get_menu_item(item_id: int, service: MenuService = Depends(get_menu_service)):
    with translate_domain_errors():
        return service.get_item(item_id)
