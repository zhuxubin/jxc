from sqlalchemy import delete, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BizError
from app.models import Menu, Role
from app.models.role import sys_role_menu
from app.schemas.role import RoleCreate, RoleOption, RoleOut, RoleUpdate


def to_out(role: Role) -> RoleOut:
    return RoleOut.model_validate(role, from_attributes=True)


async def get_role(db: AsyncSession, role_id: int) -> Role:
    role = (await db.execute(select(Role).where(Role.id == role_id))).scalar_one_or_none()
    if role is None:
        raise BizError("角色不存在", 404)
    return role


async def list_roles(
    db: AsyncSession, *, name: str | None, status: int | None, offset: int, limit: int
) -> tuple[list[Role], int]:
    conds = []
    if name:
        conds.append(Role.name.contains(name, autoescape=True))
    if status is not None:
        conds.append(Role.status == status)
    total = (await db.execute(select(func.count()).select_from(Role).where(*conds))).scalar_one()
    rows = (
        await db.execute(
            select(Role).where(*conds).order_by(Role.sort, Role.id).offset(offset).limit(limit)
        )
    ).scalars()
    return list(rows), total


async def list_options(db: AsyncSession) -> list[RoleOption]:
    rows = await db.execute(
        select(Role.id, Role.name).where(Role.status == 1).order_by(Role.sort, Role.id)
    )
    return [RoleOption(id=i, name=n) for i, n in rows]


async def create_role(db: AsyncSession, data: RoleCreate) -> Role:
    if (await db.execute(select(Role.id).where(Role.code == data.code))).first():
        raise BizError("角色编码已存在")
    role = Role(**data.model_dump(), menus=[])
    db.add(role)
    await db.commit()
    await db.refresh(role, ["id", "created_at"])  # server-side default; avoid lazy load in to_out
    return role


async def update_role(db: AsyncSession, role_id: int, data: RoleUpdate) -> Role:
    role = await get_role(db, role_id)
    for k, v in data.model_dump().items():
        setattr(role, k, v)
    await db.commit()
    return role


async def delete_role(db: AsyncSession, role_id: int) -> None:
    await get_role(db, role_id)
    # Association rows (role_menu, user_role) go via DB-level ON DELETE CASCADE.
    await db.execute(delete(Role).where(Role.id == role_id))
    await db.commit()


async def set_status(db: AsyncSession, role_id: int, status: int) -> Role:
    role = await get_role(db, role_id)
    role.status = status
    await db.commit()
    return role


async def get_menu_ids(db: AsyncSession, role_id: int) -> list[int]:
    await get_role(db, role_id)
    rows = await db.execute(
        select(sys_role_menu.c.menu_id).where(sys_role_menu.c.role_id == role_id).order_by(sys_role_menu.c.menu_id)
    )
    return list(rows.scalars())


async def set_menu_ids(db: AsyncSession, role_id: int, menu_ids: list[int]) -> None:
    await get_role(db, role_id)
    ids = set(menu_ids)
    if ids:
        found = (await db.execute(select(func.count()).select_from(Menu).where(Menu.id.in_(ids)))).scalar_one()
        if found != len(ids):
            raise BizError("菜单不存在")
    await db.execute(delete(sys_role_menu).where(sys_role_menu.c.role_id == role_id))
    if ids:
        await db.execute(insert(sys_role_menu), [{"role_id": role_id, "menu_id": m} for m in sorted(ids)])
    await db.commit()
