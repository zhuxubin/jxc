from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import Pagination, require_perm
from app.models import User
from app.schemas.common import Page
from app.schemas.user import (
    UserCreate,
    UserOut,
    UserPasswordIn,
    UserRolesIn,
    UserStatusIn,
    UserUpdate,
)
from app.services import user as svc

router = APIRouter()


@router.get("", response_model=Page[UserOut], dependencies=[Depends(require_perm("system:user:list"))])
async def list_users(
    page: Annotated[Pagination, Depends()],
    username: Annotated[str | None, Query()] = None,
    status: Annotated[int | None, Query(ge=0, le=1)] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[UserOut]:
    users, total = await svc.list_users(
        db, username=username, status=status, offset=page.offset, limit=page.limit
    )
    return Page(items=[svc.to_out(u) for u in users], total=total)


@router.get(
    "/{user_id}",
    response_model=UserOut,
    dependencies=[Depends(require_perm("system:user:list", "system:user:edit"))],
)
async def get_user(user_id: int, db: AsyncSession = Depends(get_db)) -> UserOut:
    return svc.to_out(await svc.get_user(db, user_id))


@router.post(
    "",
    status_code=201,
    response_model=UserOut,
    dependencies=[Depends(require_perm("system:user:add"))],
)
async def create_user(body: UserCreate, db: AsyncSession = Depends(get_db)) -> UserOut:
    user = await svc.create_user(db, body)
    return svc.to_out(user)


@router.put("/{user_id}", response_model=UserOut, dependencies=[Depends(require_perm("system:user:edit"))])
async def update_user(user_id: int, body: UserUpdate, db: AsyncSession = Depends(get_db)) -> UserOut:
    return svc.to_out(await svc.update_user(db, user_id, body))


@router.delete("/{user_id}", status_code=204)
async def delete_user(
    user_id: int,
    actor: User = Depends(require_perm("system:user:delete")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await svc.delete_user(db, actor, user_id)
    return Response(status_code=204)


@router.put("/{user_id}/status", response_model=UserOut)
async def set_status(
    user_id: int,
    body: UserStatusIn,
    actor: User = Depends(require_perm("system:user:edit")),
    db: AsyncSession = Depends(get_db),
) -> UserOut:
    return svc.to_out(await svc.set_status(db, actor, user_id, body.status))


@router.put("/{user_id}/password", status_code=204)
async def reset_password(
    user_id: int,
    body: UserPasswordIn,
    actor: User = Depends(require_perm("system:user:reset-pwd")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await svc.reset_password(db, actor, user_id, body.password)
    return Response(status_code=204)


@router.put("/{user_id}/roles", response_model=UserOut)
async def assign_roles(
    user_id: int,
    body: UserRolesIn,
    actor: User = Depends(require_perm("system:user:assign-role")),
    db: AsyncSession = Depends(get_db),
) -> UserOut:
    return svc.to_out(await svc.assign_roles(db, actor, user_id, body.role_ids))
