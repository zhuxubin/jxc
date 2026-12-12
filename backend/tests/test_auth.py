from sqlalchemy import delete

from app.models import User
from tests.factories import login, make_user

PW = {"old_password": "pass123", "new_password": "newpass456"}


async def test_login_ok(client, db):
    await make_user(db, "u1")
    r = await client.post("/api/auth/login", json={"username": "u1", "password": "pass123"})
    assert r.status_code == 200 and r.json()["token_type"] == "bearer"
    assert r.json()["access_token"]


async def test_login_wrong_password_400(client, db):
    await make_user(db, "u1")
    r = await client.post("/api/auth/login", json={"username": "u1", "password": "bad"})
    assert r.status_code == 400 and r.json()["detail"] == "用户名或密码错误"


async def test_login_unknown_user_400(client):
    r = await client.post("/api/auth/login", json={"username": "nobody", "password": "x"})
    assert r.status_code == 400 and r.json()["detail"] == "用户名或密码错误"


async def test_login_disabled_400(client, db):
    await make_user(db, "u1", status=0)
    r = await client.post("/api/auth/login", json={"username": "u1", "password": "pass123"})
    assert r.status_code == 400 and r.json()["detail"] == "账号已停用"


async def test_login_disabled_wrong_password_hides_status(client, db):
    await make_user(db, "u1", status=0)
    r = await client.post("/api/auth/login", json={"username": "u1", "password": "bad"})
    assert r.status_code == 400 and r.json()["detail"] == "用户名或密码错误"


async def test_login_missing_field_422(client):
    r = await client.post("/api/auth/login", json={"username": "u1"})
    assert r.status_code == 422 and isinstance(r.json()["detail"], str) and "password" in r.json()["detail"]


async def test_change_password_invalidates_old_token(client, db):
    user = await make_user(db, "u1")
    h = await login(client, "u1")
    r = await client.put("/api/auth/password", json=PW, headers=h)
    assert r.status_code == 204 and r.content == b""
    await db.refresh(user)
    assert user.token_version == 1
    assert (await client.put("/api/auth/password", json=PW, headers=h)).status_code == 401
    r = await client.post("/api/auth/login", json={"username": "u1", "password": "newpass456"})
    assert r.status_code == 200


async def test_change_password_wrong_old_400(client, db):
    await make_user(db, "u1")
    h = await login(client, "u1")
    r = await client.put(
        "/api/auth/password", json={"old_password": "nope", "new_password": "newpass456"}, headers=h
    )
    assert r.status_code == 400 and r.json()["detail"] == "原密码错误"


async def test_change_password_too_short_422(client, db):
    await make_user(db, "u1")
    h = await login(client, "u1")
    r = await client.put("/api/auth/password", json={"old_password": "pass123", "new_password": "123"}, headers=h)
    assert r.status_code == 422


async def test_disabled_user_token_401(client, db):
    user = await make_user(db, "u1")
    h = await login(client, "u1")
    user.status = 0
    await db.commit()
    r = await client.put("/api/auth/password", json=PW, headers=h)
    assert r.status_code == 401 and r.json()["detail"] == "登录已失效，请重新登录"


async def test_deleted_user_token_401(client, db):
    await make_user(db, "u1")
    h = await login(client, "u1")
    await db.execute(delete(User))
    await db.commit()
    assert (await client.put("/api/auth/password", json=PW, headers=h)).status_code == 401


async def test_no_token_401(client):
    r = await client.put("/api/auth/password", json=PW)
    assert r.status_code == 401 and r.json()["detail"] == "登录已失效，请重新登录"


async def test_garbage_token_401(client):
    r = await client.put("/api/auth/password", json=PW, headers={"Authorization": "Bearer abc"})
    assert r.status_code == 401


async def test_change_password_long_cjk_422(client, db):
    await make_user(db, "u1")
    h = await login(client, "u1")
    r = await client.put(
        "/api/auth/password", json={"old_password": "pass123", "new_password": "密" * 64}, headers=h
    )
    assert r.status_code == 422 and "new_password" in r.json()["detail"]
    # 24 CJK chars = 72 bytes is the boundary and is accepted
    r = await client.put(
        "/api/auth/password", json={"old_password": "pass123", "new_password": "密" * 24}, headers=h
    )
    assert r.status_code == 204


async def test_login_oversized_password_no_500(client, db):
    await make_user(db, "u1")
    r = await client.post("/api/auth/login", json={"username": "u1", "password": "密" * 100})
    assert r.status_code == 400
