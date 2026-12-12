import pytest
from sqlalchemy import select

from app.core.errors import BizError
from app.models import User
from app.scripts.reset_admin_password import reset_superuser_password
from tests.factories import login, make_user


async def test_reset_superuser_password(client, db):
    admin = await make_user(db, "admin", superuser=True)
    old_headers = await login(client, "admin")
    await reset_superuser_password(db, "admin", "newpass1")
    db.expire_all()
    admin = (await db.execute(select(User).where(User.username == "admin"))).scalar_one()
    assert admin.token_version == 1
    assert (await client.get("/api/auth/me", headers=old_headers)).status_code == 401
    await login(client, "admin", "newpass1")


async def test_reset_rejects_non_superuser_missing_and_weak(db):
    await make_user(db, "bob")
    await make_user(db, "admin", superuser=True)
    with pytest.raises(BizError, match="不是超级管理员"):
        await reset_superuser_password(db, "bob", "newpass1")
    with pytest.raises(BizError, match="不存在"):
        await reset_superuser_password(db, "nobody", "newpass1")
    with pytest.raises(BizError, match="密码"):
        await reset_superuser_password(db, "admin", "123")
