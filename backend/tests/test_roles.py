from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Role, User
from tests.factories import login, make_menu, make_role, make_user, make_user_with_perms

BASE = "/api/system/roles"


async def _admin(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    await make_user(db, "admin", superuser=True)
    return await login(client, "admin")


async def test_crud_role(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    r = await client.post(BASE, json={"name": "销售", "code": "sales", "sort": 2, "remark": "x"}, headers=h)
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    assert r.json()["code"] == "sales" and r.json()["status"] == 1 and r.json()["created_at"]
    await client.post(BASE, json={"name": "仓库", "code": "store", "sort": 1}, headers=h)

    r = await client.get(BASE, params={"name": "销"}, headers=h)
    assert r.json()["total"] == 1
    r = await client.get(BASE, headers=h)
    assert [i["code"] for i in r.json()["items"]] == ["store", "sales"]  # (sort, id)

    r = await client.put(f"{BASE}/{rid}", json={"name": "销售2", "sort": 5}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "销售2" and r.json()["code"] == "sales"
    r = await client.put(f"{BASE}/{rid}", json={"name": "a", "code": "new"}, headers=h)
    assert r.status_code == 422

    r = await client.put(f"{BASE}/{rid}/status", json={"status": 0}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == 0
    r = await client.get(BASE, params={"status": 0}, headers=h)
    assert [i["id"] for i in r.json()["items"]] == [rid]

    assert (await client.delete(f"{BASE}/{rid}", headers=h)).status_code == 204
    for resp in (
        await client.put(f"{BASE}/{rid}", json={"name": "a"}, headers=h),
        await client.delete(f"{BASE}/{rid}", headers=h),
        await client.put(f"{BASE}/{rid}/status", json={"status": 1}, headers=h),
        await client.get(f"{BASE}/{rid}/menus", headers=h),
        await client.put(f"{BASE}/{rid}/menus", json={"menu_ids": []}, headers=h),
    ):
        assert resp.status_code == 404 and resp.json()["detail"] == "角色不存在", resp.text


async def test_duplicate_role_code_400(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    body = {"name": "A", "code": "dup"}
    assert (await client.post(BASE, json=body, headers=h)).status_code == 201
    r = await client.post(BASE, json=body, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "角色编码已存在"
    r = await client.post(BASE, json={"name": "A", "code": "a-b"}, headers=h)
    assert r.status_code == 422


async def test_permission_required(client: AsyncClient, db: AsyncSession) -> None:
    await make_user_with_perms(db, "nobody", [])
    h = await login(client, "nobody")
    assert (await client.get(BASE, headers=h)).status_code == 403
    assert (await client.post(BASE, json={"name": "A", "code": "aa"}, headers=h)).status_code == 403


async def test_options_requires_login_only(client: AsyncClient, db: AsyncSession) -> None:
    await make_user(db, "plain")
    await make_role(db, "on_b")
    await make_role(db, "off", status=0)
    h = await login(client, "plain")
    r = await client.get(f"{BASE}/options", headers=h)
    assert r.status_code == 200
    assert [o["name"] for o in r.json()] == ["on_b"]
    assert set(r.json()[0]) == {"id", "name"}
    assert (await client.get(f"{BASE}/options")).status_code == 401


async def test_save_and_get_role_menus(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    role = await make_role(db, "r1")
    m1 = await make_menu(db, "B", "m1", perm="a:b")
    m2 = await make_menu(db, "B", "m2", perm="a:c")
    r = await client.put(f"{BASE}/{role.id}/menus", json={"menu_ids": [m2.id, m1.id, m2.id]}, headers=h)
    assert r.status_code == 204
    r = await client.get(f"{BASE}/{role.id}/menus", headers=h)
    assert r.json() == {"menu_ids": sorted([m1.id, m2.id])}
    await client.put(f"{BASE}/{role.id}/menus", json={"menu_ids": [m1.id]}, headers=h)
    assert (await client.get(f"{BASE}/{role.id}/menus", headers=h)).json() == {"menu_ids": [m1.id]}
    await client.put(f"{BASE}/{role.id}/menus", json={"menu_ids": []}, headers=h)
    assert (await client.get(f"{BASE}/{role.id}/menus", headers=h)).json() == {"menu_ids": []}


async def test_save_role_menus_unknown_id_400(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    role = await make_role(db, "r1")
    m1 = await make_menu(db, "B", "m1", perm="a:b")
    await client.put(f"{BASE}/{role.id}/menus", json={"menu_ids": [m1.id]}, headers=h)
    r = await client.put(f"{BASE}/{role.id}/menus", json={"menu_ids": [m1.id, 99999]}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "菜单不存在"
    assert (await client.get(f"{BASE}/{role.id}/menus", headers=h)).json() == {"menu_ids": [m1.id]}


async def test_role_perm_change_takes_effect_immediately(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    user = await make_user_with_perms(db, "worker", ["x:y"])
    wh = await login(client, "worker")
    assert (await client.get("/api/auth/me", headers=wh)).json()["perms"] == ["x:y"]
    role_id = user.roles[0].id
    m2 = await make_menu(db, "B", "m2", perm="x:z")
    r = await client.put(f"{BASE}/{role_id}/menus", json={"menu_ids": [m2.id]}, headers=h)
    assert r.status_code == 204
    assert (await client.get("/api/auth/me", headers=wh)).json()["perms"] == ["x:z"]


async def test_delete_role_removes_user_links(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    user = await make_user_with_perms(db, "worker", ["x:y"])
    wh = await login(client, "worker")
    role_id = user.roles[0].id
    assert (await client.delete(f"{BASE}/{role_id}", headers=h)).status_code == 204
    assert (await client.get("/api/auth/me", headers=wh)).json()["perms"] == []
    db.expire_all()
    assert (await db.execute(select(Role).where(Role.id == role_id))).first() is None
    assert (await db.execute(select(User).where(User.username == "worker"))).scalar_one()
