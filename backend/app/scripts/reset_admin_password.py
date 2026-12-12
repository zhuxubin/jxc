import argparse
import asyncio
import getpass
import sys

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BizError
from app.core.security import hash_password
from app.models import User
from app.schemas.auth import PasswordStr

_password_adapter = TypeAdapter(PasswordStr)


async def reset_superuser_password(db: AsyncSession, username: str, password: str) -> None:
    try:
        _password_adapter.validate_python(password)
    except ValidationError as e:
        raise BizError("密码需 6-64 位且不超过 72 字节") from e
    user = (await db.execute(select(User).where(User.username == username))).scalar_one_or_none()
    if user is None:
        raise BizError(f"用户 {username} 不存在")
    if not user.is_superuser:
        raise BizError(f"用户 {username} 不是超级管理员，拒绝重置")
    user.password_hash = hash_password(password)
    user.token_version += 1
    await db.commit()


async def _main(username: str, password: str) -> None:
    from app.core.db import SessionLocal, engine

    try:
        async with SessionLocal() as db:
            await reset_superuser_password(db, username, password)
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="重置超级管理员密码")
    parser.add_argument("username", nargs="?", default="admin")
    parser.add_argument("--password", help="新密码（省略则交互输入）")
    args = parser.parse_args()
    password = args.password
    if password is None:
        password = getpass.getpass("新密码: ")
        if password != getpass.getpass("再次输入: "):
            print("两次输入不一致", file=sys.stderr)
            sys.exit(1)
    try:
        asyncio.run(_main(args.username, password))
    except BizError as e:
        print(f"失败：{e.detail}", file=sys.stderr)
        sys.exit(1)
    print(f"已重置 {args.username} 的密码，旧登录态已失效")


if __name__ == "__main__":
    main()
