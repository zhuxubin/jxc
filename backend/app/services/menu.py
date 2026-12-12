from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BizError
from app.models import Menu
from app.schemas.menu import MenuCreate, MenuNode, MenuUpdate
from app.services.permission import build_tree


def to_node(menu: Menu) -> MenuNode:
    return MenuNode.model_validate(menu)


async def get_tree(db: AsyncSession) -> list[MenuNode]:
    rows = (await db.execute(select(Menu))).scalars().all()
    return build_tree(rows)


async def _get(db: AsyncSession, menu_id: int) -> Menu:
    menu = (await db.execute(select(Menu).where(Menu.id == menu_id))).scalar_one_or_none()
    if menu is None:
        raise BizError("菜单不存在", 404)
    return menu


async def _validate(db: AsyncSession, data: MenuCreate | MenuUpdate, self_id: int | None) -> None:
    if data.type == "B" and not data.perm:
        raise BizError("按钮必须填写权限码")
    if data.type == "M" and not (data.path and data.component):
        raise BizError("页面必须填写路由路径和组件")
    if data.type == "D" and not data.path:
        raise BizError("目录必须填写路由路径")

    if data.parent_id == 0:
        if data.type == "B":
            raise BizError("按钮的上级必须是页面")
    else:
        parent = (await db.execute(select(Menu).where(Menu.id == data.parent_id))).scalar_one_or_none()
        if parent is None:
            raise BizError("上级菜单不存在")
        if parent.type == "B":
            raise BizError("按钮不能作为上级菜单")
        if data.type == "B" and parent.type != "M":
            raise BizError("按钮的上级必须是页面")
        if self_id is not None:
            await _check_cycle(db, self_id, data.parent_id)

    if data.perm:
        q = select(Menu.id).where(Menu.perm == data.perm)
        if self_id is not None:
            q = q.where(Menu.id != self_id)
        if (await db.execute(q)).first():
            raise BizError("权限码已存在")


async def _check_cycle(db: AsyncSession, self_id: int, new_parent_id: int) -> None:
    parents = dict((await db.execute(select(Menu.id, Menu.parent_id))).all())
    cur, seen = new_parent_id, set()
    while cur != 0 and cur not in seen:
        if cur == self_id:
            raise BizError("上级菜单不能是自身或其下级")
        seen.add(cur)
        cur = parents.get(cur, 0)


async def create_menu(db: AsyncSession, data: MenuCreate) -> Menu:
    await _validate(db, data, None)
    menu = Menu(**data.model_dump())
    db.add(menu)
    await db.commit()
    return menu


async def update_menu(db: AsyncSession, menu_id: int, data: MenuUpdate) -> Menu:
    menu = await _get(db, menu_id)
    if menu.is_builtin and (data.perm != menu.perm or data.type != menu.type):
        raise BizError("内置菜单不可修改权限码和类型")
    if menu.is_builtin and menu.type in ("D", "M") and data.status == 0:
        raise BizError("内置菜单不可停用")
    if menu.is_builtin and menu.type == "M" and data.component != menu.component:
        raise BizError("内置菜单不可修改组件")
    await _validate(db, data, menu_id)
    if data.type != menu.type:
        child_types = (await db.execute(select(Menu.type).where(Menu.parent_id == menu_id))).scalars().all()
        if data.type == "B" and child_types:
            raise BizError("按钮不能作为上级菜单")
        if data.type != "M" and "B" in child_types:
            raise BizError("按钮的上级必须是页面")
    for k, v in data.model_dump().items():
        setattr(menu, k, v)
    await db.commit()
    return menu


async def delete_menu(db: AsyncSession, menu_id: int) -> None:
    menu = await _get(db, menu_id)
    if menu.is_builtin:
        raise BizError("内置菜单不可删除")
    if (await db.execute(select(Menu.id).where(Menu.parent_id == menu_id).limit(1))).first():
        raise BizError("请先删除子菜单")
    # role_menu rows go via DB-level ON DELETE CASCADE.
    await db.execute(delete(Menu).where(Menu.id == menu_id))
    await db.commit()
