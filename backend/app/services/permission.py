from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Menu, Role, User, sys_role_menu, sys_user_role
from app.schemas.menu import MenuNode


def build_tree(rows: Sequence[Menu]) -> list[MenuNode]:
    """Build a sorted menu tree; nodes whose parent is absent from rows are dropped."""
    nodes = {r.id: MenuNode.model_validate(r) for r in rows}
    roots: list[MenuNode] = []
    for node in nodes.values():
        if node.parent_id == 0:
            roots.append(node)
        elif node.parent_id in nodes:
            nodes[node.parent_id].children.append(node)

    def sort_rec(items: list[MenuNode]) -> None:
        items.sort(key=lambda n: (n.sort, n.id))
        for n in items:
            sort_rec(n.children)

    sort_rec(roots)
    return roots


def _user_menus_stmt(user: User):
    if user.is_superuser:
        return select(Menu).where(Menu.status == 1)
    return (
        select(Menu)
        .join(sys_role_menu, sys_role_menu.c.menu_id == Menu.id)
        .join(Role, Role.id == sys_role_menu.c.role_id)
        .join(sys_user_role, sys_user_role.c.role_id == Role.id)
        .where(sys_user_role.c.user_id == user.id, Role.status == 1, Menu.status == 1)
        .distinct()
    )


async def get_user_perms(db: AsyncSession, user: User) -> set[str]:
    stmt = _user_menus_stmt(user).where(Menu.perm.is_not(None))
    rows = (await db.execute(stmt)).scalars().all()
    return {m.perm for m in rows if m.perm}


async def get_user_menu_tree(db: AsyncSession, user: User) -> list[MenuNode]:
    stmt = _user_menus_stmt(user).where(Menu.type.in_(("D", "M")))
    rows = (await db.execute(stmt)).scalars().all()
    return build_tree(rows)
