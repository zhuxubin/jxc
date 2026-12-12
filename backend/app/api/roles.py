from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import Pagination, get_current_user, require_perm
from app.schemas.common import Page
from app.schemas.role import (
    RoleCreate,
    RoleMenusIn,
    RoleMenusOut,
    RoleOption,
    RoleOut,
    RoleStatusIn,
    RoleUpdate,
)
from app.services import role as svc

router = APIRouter()


@router.get("", response_model=Page[RoleOut], dependencies=[Depends(require_perm("system:role:list"))])
async def list_roles(
    page: Annotated[Pagination, Depends()],
    name: Annotated[str | None, Query()] = None,
    status: Annotated[int | None, Query(ge=0, le=1)] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[RoleOut]:
    roles, total = await svc.list_roles(db, name=name, status=status, offset=page.offset, limit=page.limit)
    return Page(items=[svc.to_out(r) for r in roles], total=total)


# Must stay before the /{role_id} routes.
@router.get("/options", response_model=list[RoleOption], dependencies=[Depends(get_current_user)])
async def role_options(db: AsyncSession = Depends(get_db)) -> list[RoleOption]:
    return await svc.list_options(db)


@router.post(
    "", status_code=201, response_model=RoleOut, dependencies=[Depends(require_perm("system:role:add"))]
)
async def create_role(body: RoleCreate, db: AsyncSession = Depends(get_db)) -> RoleOut:
    return svc.to_out(await svc.create_role(db, body))


@router.put("/{role_id}", response_model=RoleOut, dependencies=[Depends(require_perm("system:role:edit"))])
async def update_role(role_id: int, body: RoleUpdate, db: AsyncSession = Depends(get_db)) -> RoleOut:
    return svc.to_out(await svc.update_role(db, role_id, body))


@router.delete("/{role_id}", status_code=204, dependencies=[Depends(require_perm("system:role:delete"))])
async def delete_role(role_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.delete_role(db, role_id)
    return Response(status_code=204)


@router.put("/{role_id}/status", response_model=RoleOut, dependencies=[Depends(require_perm("system:role:edit"))])
async def set_status(role_id: int, body: RoleStatusIn, db: AsyncSession = Depends(get_db)) -> RoleOut:
    return svc.to_out(await svc.set_status(db, role_id, body.status))


@router.get(
    "/{role_id}/menus",
    response_model=RoleMenusOut,
    dependencies=[Depends(require_perm("system:role:assign-perm"))],
)
async def get_menus(role_id: int, db: AsyncSession = Depends(get_db)) -> RoleMenusOut:
    return RoleMenusOut(menu_ids=await svc.get_menu_ids(db, role_id))


@router.put("/{role_id}/menus", status_code=204, dependencies=[Depends(require_perm("system:role:assign-perm"))])
async def set_menus(role_id: int, body: RoleMenusIn, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.set_menu_ids(db, role_id, body.menu_ids)
    return Response(status_code=204)
