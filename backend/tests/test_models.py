import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.models import Menu, Role, User, sys_role_menu, sys_user_role


async def test_perm_unique_allows_multiple_null(db):
    db.add_all([Menu(type="D", name="a"), Menu(type="D", name="b")])
    await db.commit()


async def test_perm_unique(db):
    db.add(Menu(type="B", name="a", perm="x:y:z"))
    await db.commit()
    db.add(Menu(type="B", name="b", perm="x:y:z"))
    with pytest.raises(IntegrityError):
        await db.commit()


async def test_delete_role_cascades_links(db):
    user = User(username="u1", password_hash="h", nickname="n")
    role = Role(name="r", code="r1")
    menu = Menu(type="B", name="m", perm="a:b:c")
    user.roles.append(role)
    role.menus.append(menu)
    db.add_all([user, role, menu])
    await db.commit()
    role_id = role.id

    await db.delete(role)
    await db.commit()

    for table in (sys_user_role, sys_role_menu):
        n = await db.scalar(
            select(func.count()).select_from(table).where(table.c.role_id == role_id)
        )
        assert n == 0
