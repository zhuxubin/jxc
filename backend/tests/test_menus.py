from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Menu
from app.models.role import sys_role_menu
from tests.factories import login, make_menu, make_role, make_user, make_user_with_perms

BASE = "/api/system/menus"


async def _admin(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    await make_user(db, "admin", superuser=True)
    return await login(client, "admin")


def _flat(nodes: list[dict]) -> list[dict]:
    out = []
    for n in nodes:
        out.append(n)
        out.extend(_flat(n["children"]))
    return out


async def test_tree_contains_buttons_and_disabled(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    d = await make_menu(db, "D", "sys", path="/sys")
    m = await make_menu(db, "M", "users", parent_id=d.id, path="u", component="U", status=0)
    await make_menu(db, "B", "add", parent_id=m.id, perm="x:add")
    r = await client.get(BASE, headers=h)
    assert r.status_code == 200
    assert [n["name"] for n in _flat(r.json())] == ["sys", "users", "add"]


async def test_create_validation(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    d = await make_menu(db, "D", "sys", path="/sys")
    m = await make_menu(db, "M", "users", parent_id=d.id, path="u", component="U")
    b = await make_menu(db, "B", "b", parent_id=m.id, perm="b:b")
    cases = [
        ({"type": "B", "name": "x", "parent_id": m.id}, "按钮必须填写权限码"),
        ({"type": "B", "name": "x", "perm": "", "parent_id": m.id}, "按钮必须填写权限码"),
        ({"type": "B", "name": "x", "perm": "y:z", "parent_id": d.id}, "按钮的上级必须是页面"),
        ({"type": "B", "name": "x", "perm": "y:z"}, "按钮的上级必须是页面"),
        ({"type": "M", "name": "x", "path": "p"}, "页面必须填写路由路径和组件"),
        ({"type": "D", "name": "x"}, "目录必须填写路由路径"),
        ({"type": "D", "name": "x", "path": "/p", "parent_id": 9999}, "上级菜单不存在"),
        ({"type": "B", "name": "x", "perm": "y:z", "parent_id": b.id}, "按钮不能作为上级菜单"),
    ]
    for body, msg in cases:
        r = await client.post(BASE, json=body, headers=h)
        assert r.status_code == 400 and r.json()["detail"] == msg, (body, r.text)
    r = await client.post(BASE, json={"type": "B", "name": "ok", "perm": "ok:ok", "parent_id": m.id}, headers=h)
    assert r.status_code == 201 and r.json()["children"] == [] and r.json()["is_builtin"] is False
    r = await client.post(BASE, json={"type": "D", "name": "x", "path": "/x", "is_builtin": True}, headers=h)
    assert r.status_code == 422


async def test_duplicate_perm_400(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    m = await make_menu(db, "M", "p", path="p", component="C")
    await make_menu(db, "B", "a", parent_id=m.id, perm="dup:a")
    other = await make_menu(db, "B", "o", parent_id=m.id, perm="dup:o")
    body = {"type": "B", "name": "n", "perm": "dup:a", "parent_id": m.id}
    r = await client.post(BASE, json=body, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "权限码已存在"
    r = await client.put(f"{BASE}/{other.id}", json=body, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "权限码已存在"
    r = await client.put(f"{BASE}/{other.id}", json={**body, "perm": "dup:o"}, headers=h)
    assert r.status_code == 200


async def _builtin(db: AsyncSession) -> Menu:
    m = await make_menu(db, "M", "p", path="p", component="C")
    b = await make_menu(db, "B", "b", parent_id=m.id, perm="bi:b")
    b.is_builtin = True
    await db.commit()
    return b


async def test_builtin_perm_locked(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    b = await _builtin(db)
    base = {"type": "B", "name": "b", "perm": "bi:b", "parent_id": b.parent_id}
    for body in ({**base, "perm": "bi:c"}, {"type": "D", "name": "b", "path": "/b"}):
        r = await client.put(f"{BASE}/{b.id}", json=body, headers=h)
        assert r.status_code == 400 and r.json()["detail"] == "内置菜单不可修改权限码和类型", r.text


async def test_builtin_name_sort_editable(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    b = await _builtin(db)
    body = {"type": "B", "name": "新名", "perm": "bi:b", "parent_id": b.parent_id, "sort": 7, "status": 0}
    r = await client.put(f"{BASE}/{b.id}", json=body, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "新名" and r.json()["sort"] == 7 and r.json()["status"] == 0
    assert r.json()["is_builtin"] is True
    r = await client.put(f"{BASE}/99999", json=body, headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "菜单不存在"


async def test_builtin_not_deletable(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    b = await _builtin(db)
    r = await client.delete(f"{BASE}/{b.id}", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "内置菜单不可删除"
    r = await client.delete(f"{BASE}/99999", headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "菜单不存在"


async def test_delete_with_children_400(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    d = await make_menu(db, "D", "d", path="/d")
    await make_menu(db, "D", "c", parent_id=d.id, path="/c")
    r = await client.delete(f"{BASE}/{d.id}", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "请先删除子菜单"


async def test_parent_cycle_rejected(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    a = await make_menu(db, "D", "a", path="/a")
    b = await make_menu(db, "D", "b", parent_id=a.id, path="/b")
    c = await make_menu(db, "D", "c", parent_id=b.id, path="/c")
    for pid in (a.id, c.id, b.id):
        r = await client.put(f"{BASE}/{a.id}", json={"type": "D", "name": "a", "path": "/a", "parent_id": pid}, headers=h)
        assert r.status_code == 400 and r.json()["detail"] == "上级菜单不能是自身或其下级", (pid, r.text)
    r = await client.put(f"{BASE}/{c.id}", json={"type": "D", "name": "c", "path": "/c", "parent_id": 0}, headers=h)
    assert r.status_code == 200 and r.json()["parent_id"] == 0


async def test_delete_menu_cleans_role_links(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    d = await make_menu(db, "D", "d", path="/d")
    await make_role(db, "r1", menus=[d])
    did = d.id
    assert (await client.delete(f"{BASE}/{did}", headers=h)).status_code == 204
    db.expire_all()
    assert (await db.execute(select(sys_role_menu))).all() == []
    assert (await db.execute(select(Menu).where(Menu.id == did))).first() is None


async def test_role_assigner_can_read_tree(client: AsyncClient, db: AsyncSession) -> None:
    await make_user_with_perms(db, "ra", ["system:role:assign-perm"])
    h = await login(client, "ra")
    assert (await client.get(BASE, headers=h)).status_code == 200
    await make_user_with_perms(db, "nobody", ["other:perm"])
    h2 = await login(client, "nobody")
    assert (await client.get(BASE, headers=h2)).status_code == 403
    assert (await client.post(BASE, json={"type": "D", "name": "x", "path": "/x"}, headers=h2)).status_code == 403


async def test_type_change_with_children(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    d = await make_menu(db, "D", "d", path="/d")
    m = await make_menu(db, "M", "m", parent_id=d.id, path="m", component="C")
    await make_menu(db, "B", "b", parent_id=m.id, perm="tc:b")
    as_b = {"type": "B", "name": "m", "perm": "tc:m", "parent_id": d.id}
    as_d = {"type": "D", "name": "m", "path": "/m", "parent_id": d.id}
    # d is a directory, so B-under-D is rejected first; use a page parent for the B case
    p = await make_menu(db, "M", "p", path="p", component="C")
    m2 = await make_menu(db, "M", "m2", parent_id=d.id, path="m2", component="C")
    await make_menu(db, "B", "b2", parent_id=m2.id, perm="tc:b2")
    r = await client.put(f"{BASE}/{m2.id}", json={**as_b, "perm": "tc:m2", "parent_id": p.id}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "按钮不能作为上级菜单", r.text
    r = await client.put(f"{BASE}/{m.id}", json=as_d, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "按钮的上级必须是页面", r.text
    # D with only M children -> M is fine
    d2 = await make_menu(db, "D", "d2", path="/d2")
    await make_menu(db, "M", "c", parent_id=d2.id, path="c", component="C")
    r = await client.put(f"{BASE}/{d2.id}", json={"type": "M", "name": "d2", "path": "/d2", "component": "C"}, headers=h)
    assert r.status_code == 200, r.text


async def test_strip_fields(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    d = await make_menu(db, "D", "d", path="/d")
    m = await make_menu(db, "M", "m", parent_id=d.id, path="m", component="C")
    r = await client.post(BASE, json={"type": "B", "name": "x", "perm": " a:b ", "parent_id": m.id}, headers=h)
    assert r.status_code == 201 and r.json()["perm"] == "a:b"


async def _builtin_page(db: AsyncSession, type: str = "M") -> Menu:
    m = await make_menu(db, type, "pg", path="/pg", component="pg/x" if type == "M" else None)
    m.is_builtin = True
    await db.commit()
    return m


async def test_builtin_dm_cannot_be_disabled(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    for t in ("D", "M"):
        m = await _builtin_page(db, t)
        body = {"type": t, "name": "pg", "path": "/pg", "component": m.component, "status": 0}
        r = await client.put(f"{BASE}/{m.id}", json=body, headers=h)
        assert r.status_code == 400 and r.json()["detail"] == "内置菜单不可停用", r.text


async def test_builtin_page_component_locked_path_editable(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    m = await _builtin_page(db)
    body = {"type": "M", "name": "pg", "path": "/pg", "component": "other/y"}
    r = await client.put(f"{BASE}/{m.id}", json=body, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "内置菜单不可修改组件", r.text
    r = await client.put(f"{BASE}/{m.id}", json={**body, "component": "pg/x", "path": "/new"}, headers=h)
    assert r.status_code == 200 and r.json()["path"] == "/new"
