import copy

from sqlalchemy import func, select

from app.models import Menu, User
from app.scripts.seed import run_seed, seed_menus
from app.scripts.seeds import system
from app.scripts.seeds.base import SeedNode
from tests.factories import login


async def _count(db, model) -> int:
    return (await db.execute(select(func.count()).select_from(model))).scalar_one()


async def _menu(db, key: str) -> Menu:
    return (await db.execute(select(Menu).where(Menu.seed_key == key))).scalar_one()


async def test_seed_creates_admin_and_menus(db):
    await run_seed(db)
    assert await _count(db, User) == 1
    assert await _count(db, Menu) == 65
    builtin = (await db.execute(select(func.count()).select_from(Menu).where(Menu.is_builtin.is_(True)))).scalar_one()
    assert builtin == 65
    admin = (await db.execute(select(User).where(User.username == "admin"))).scalar_one()
    assert admin.is_superuser and admin.nickname == "超级管理员"


async def test_seed_idempotent(db):
    await run_seed(db)
    n = await _count(db, Menu)
    assert await seed_menus(db, system.MENUS) == 0
    await db.commit()
    await run_seed(db)
    assert await _count(db, Menu) == n
    assert await _count(db, User) == 1


async def test_seed_does_not_overwrite(db):
    await run_seed(db)
    m = await _menu(db, "system.user")
    m.name, m.sort = "账号管理", 9
    await db.commit()
    await run_seed(db)
    db.expire_all()
    m = await _menu(db, "system.user")
    assert (m.name, m.sort) == ("账号管理", 9)


async def test_seed_adds_new_child_under_existing(db):
    await run_seed(db)
    nodes = copy.deepcopy(system.MENUS)
    user_page = nodes[0].children[0]
    assert user_page.key == "system.user"
    user_page.children.append(SeedNode("system.user.export", "B", "导出", perm="system:user:export", sort=6))
    assert await seed_menus(db, nodes) == 1
    await db.commit()
    parent = await _menu(db, "system.user")
    child = await _menu(db, "system.user.export")
    assert child.parent_id == parent.id and child.is_builtin
    assert await _count(db, Menu) == 66


async def test_seed_admin_can_login(client, db):
    await run_seed(db)
    headers = await login(client, "admin", "admin123")
    assert headers


async def test_seed_perm_clash_raises_clear_error(db):
    import pytest

    from app.scripts.seed import SeedError

    db.add(Menu(type="B", name="手工", perm="system:user:add", parent_id=0))
    await db.commit()
    with pytest.raises(SeedError, match="system.user.add.*system:user:add"):
        await seed_menus(db, system.MENUS)
    await db.rollback()
