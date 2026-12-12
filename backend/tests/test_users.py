from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import User
from tests.factories import login, make_role, make_user, make_user_with_perms

BASE = "/api/system/users"


async def _admin(db: AsyncSession, client: AsyncClient) -> tuple[User, dict[str, str]]:
    admin = await make_user(db, "admin", superuser=True)
    return admin, await login(client, "admin")


async def test_list_filter_and_paginate(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    for i in range(3):
        await make_user(db, f"alice{i}")
    await make_user(db, "bob", status=0)
    r = await client.get(BASE, params={"username": "alice", "page_size": 2}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3 and len(body["items"]) == 2
    assert body["items"][0]["username"] == "alice2"  # id desc
    assert "password_hash" not in body["items"][0]
    r = await client.get(BASE, params={"status": 0}, headers=h)
    assert [u["username"] for u in r.json()["items"]] == ["bob"]
    r = await client.get(BASE, params={"page": 0}, headers=h)
    assert r.status_code == 422


async def test_create_user(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    r = await client.post(
        BASE,
        json={"username": "newbie", "password": "secret1", "nickname": "N", "email": "a@b.com"},
        headers=h,
    )
    assert r.status_code == 201
    assert r.json()["username"] == "newbie" and r.json()["role_ids"] == []
    await login(client, "newbie", "secret1")


async def test_create_validation(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    ok = {"username": "abc", "password": "secret1", "nickname": "N"}
    for patch in ({"username": "a b"}, {"username": "ab"}, {"password": "x" * 30 + "中" * 20}, {"email": "nope"}):
        r = await client.post(BASE, json={**ok, **patch}, headers=h)
        assert r.status_code == 422, patch


async def test_duplicate_username_400(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    await make_user(db, "dup")
    r = await client.post(BASE, json={"username": "dup", "password": "secret1", "nickname": "N"}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "用户名已存在"


async def test_create_rejects_is_superuser(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    r = await client.post(
        BASE,
        json={"username": "evil", "password": "secret1", "nickname": "N", "is_superuser": True},
        headers=h,
    )
    assert r.status_code == 422
    u = await make_user(db, "t")
    r = await client.put(f"{BASE}/{u.id}", json={"nickname": "x", "is_superuser": True}, headers=h)
    assert r.status_code == 422


async def test_get_update_and_404(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    u = await make_user(db, "t")
    r = await client.put(f"{BASE}/{u.id}", json={"nickname": "新昵称", "phone": "123"}, headers=h)
    assert r.status_code == 200 and r.json()["nickname"] == "新昵称"
    r = await client.get(f"{BASE}/{u.id}", headers=h)
    assert r.json()["phone"] == "123"
    for method, suffix, body in [
        ("GET", "", None),
        ("PUT", "", {"nickname": "x"}),
        ("DELETE", "", None),
        ("PUT", "/status", {"status": 0}),
        ("PUT", "/password", {"password": "secret1"}),
        ("PUT", "/roles", {"role_ids": []}),
    ]:
        r = await client.request(method, f"{BASE}/99999{suffix}", json=body, headers=h)
        assert r.status_code == 404 and r.json()["detail"] == "用户不存在", (method, suffix)


async def test_delete_user(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    role = await make_role(db, "r")
    u = await make_user(db, "t", roles=[role])
    r = await client.delete(f"{BASE}/{u.id}", headers=h)
    assert r.status_code == 204
    db.expire_all()
    assert (await db.execute(select(User).where(User.username == "t"))).scalar_one_or_none() is None


async def test_cannot_delete_self(client: AsyncClient, db: AsyncSession) -> None:
    admin, h = await _admin(db, client)
    r = await client.delete(f"{BASE}/{admin.id}", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "不能删除或停用当前登录账号"
    r = await client.put(f"{BASE}/{admin.id}/status", json={"status": 0}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "不能删除或停用当前登录账号"


async def test_cannot_disable_superuser(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    other = await make_user(db, "root2", superuser=True)
    r = await client.delete(f"{BASE}/{other.id}", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "不能删除或停用超级管理员"
    r = await client.put(f"{BASE}/{other.id}/status", json={"status": 0}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "不能删除或停用超级管理员"
    r = await client.put(f"{BASE}/{other.id}/status", json={"status": 1}, headers=h)
    assert r.status_code == 200


async def test_status_toggle(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    u = await make_user(db, "t")
    r = await client.put(f"{BASE}/{u.id}/status", json={"status": 0}, headers=h)
    assert r.status_code == 200 and r.json()["status"] == 0
    r = await client.put(f"{BASE}/{u.id}/status", json={"status": 2}, headers=h)
    assert r.status_code == 422


async def test_reset_password_invalidates_tokens(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    u = await make_user(db, "t")
    old = await login(client, "t")
    r = await client.put(f"{BASE}/{u.id}/password", json={"password": "newpass1"}, headers=h)
    assert r.status_code == 204
    assert (await client.get("/api/auth/me", headers=old)).status_code == 401
    await login(client, "t", "newpass1")
    r = await client.put(f"{BASE}/{u.id}/password", json={"password": "中" * 25}, headers=h)
    assert r.status_code == 422


async def test_assign_roles_replaces(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    r1, r2 = await make_role(db, "r1"), await make_role(db, "r2")
    u = await make_user(db, "t")
    r = await client.put(f"{BASE}/{u.id}/roles", json={"role_ids": [r1.id, r2.id, r2.id]}, headers=h)
    assert r.status_code == 200 and sorted(r.json()["role_ids"]) == sorted([r1.id, r2.id])
    r = await client.put(f"{BASE}/{u.id}/roles", json={"role_ids": [r2.id]}, headers=h)
    assert r.json()["role_ids"] == [r2.id]
    assert (await client.get(f"{BASE}/{u.id}", headers=h)).json()["role_ids"] == [r2.id]
    r = await client.put(f"{BASE}/{u.id}/roles", json={"role_ids": [r2.id, 9999]}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "角色不存在"
    r = await client.put(f"{BASE}/{u.id}/roles", json={"role_ids": []}, headers=h)
    assert r.status_code == 200 and r.json()["role_ids"] == []


async def test_requires_perm(client: AsyncClient, db: AsyncSession) -> None:
    await make_user_with_perms(db, "viewer", ["system:user:list"])
    h = await login(client, "viewer")
    r = await client.post(BASE, json={"username": "abc", "password": "secret1", "nickname": "N"}, headers=h)
    assert r.status_code == 403
    assert (await client.get(BASE, headers=h)).status_code == 200
    assert (await client.get(BASE)).status_code == 401


async def test_detail_allowed_with_edit_only(client: AsyncClient, db: AsyncSession) -> None:
    u = await make_user_with_perms(db, "editor", ["system:user:edit"])
    h = await login(client, "editor")
    assert (await client.get(f"{BASE}/{u.id}", headers=h)).status_code == 200
    assert (await client.get(BASE, headers=h)).status_code == 403


async def test_non_superuser_cannot_touch_superuser_credentials(client: AsyncClient, db: AsyncSession) -> None:
    admin = await make_user(db, "admin", superuser=True)
    await make_user_with_perms(db, "ops", ["system:user:reset-pwd", "system:user:assign-role"])
    h = await login(client, "ops")
    msg = "不能修改超级管理员的密码或角色"
    r = await client.put(f"{BASE}/{admin.id}/password", json={"password": "hacked1"}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == msg
    r = await client.put(f"{BASE}/{admin.id}/roles", json={"role_ids": []}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == msg
    await login(client, "admin")  # password unchanged


async def test_superuser_can_reset_own_password(client: AsyncClient, db: AsyncSession) -> None:
    admin, h = await _admin(db, client)
    r = await client.put(f"{BASE}/{admin.id}/password", json={"password": "newpass1"}, headers=h)
    assert r.status_code == 204
    await login(client, "admin", "newpass1")


async def test_list_status_param_validated(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    assert (await client.get(BASE, params={"status": 5}, headers=h)).status_code == 422


async def test_update_keeps_dept_id(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    u = await make_user(db, "dept")
    u.dept_id = 7
    await db.commit()
    r = await client.put(f"{BASE}/{u.id}", json={"nickname": "改名"}, headers=h)
    assert r.status_code == 200 and r.json()["dept_id"] == 7
    r = await client.put(f"{BASE}/{u.id}", json={"nickname": "x", "dept_id": 1}, headers=h)
    assert r.status_code == 422


async def test_created_at_is_utc_aware(client: AsyncClient, db: AsyncSession) -> None:
    _, h = await _admin(db, client)
    r = await client.get(BASE, headers=h)
    assert r.json()["items"][0]["created_at"].endswith(("Z", "+00:00"))
    await make_role(db, "r1")
    r = await client.get("/api/system/roles", headers=h)
    assert r.json()["items"][0]["created_at"].endswith(("Z", "+00:00"))
