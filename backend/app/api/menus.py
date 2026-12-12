from fastapi import APIRouter, Depends, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import require_perm
from app.schemas.menu import MenuCreate, MenuNode, MenuUpdate
from app.services import menu as svc

router = APIRouter()


@router.get(
    "",
    response_model=list[MenuNode],
    dependencies=[Depends(require_perm("system:menu:list", "system:role:assign-perm"))],
)
async def list_menus(db: AsyncSession = Depends(get_db)) -> list[MenuNode]:
    return await svc.get_tree(db)


@router.post("", status_code=201, response_model=MenuNode, dependencies=[Depends(require_perm("system:menu:add"))])
async def create_menu(body: MenuCreate, db: AsyncSession = Depends(get_db)) -> MenuNode:
    return svc.to_node(await svc.create_menu(db, body))


@router.put("/{menu_id}", response_model=MenuNode, dependencies=[Depends(require_perm("system:menu:edit"))])
async def update_menu(menu_id: int, body: MenuUpdate, db: AsyncSession = Depends(get_db)) -> MenuNode:
    return svc.to_node(await svc.update_menu(db, menu_id, body))


@router.delete("/{menu_id}", status_code=204, dependencies=[Depends(require_perm("system:menu:delete"))])
async def delete_menu(menu_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.delete_menu(db, menu_id)
    return Response(status_code=204)
