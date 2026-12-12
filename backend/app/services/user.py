from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import BizError
from app.core.security import hash_password
from app.models import Role, User
from app.schemas.user import UserCreate, UserOut, UserUpdate


def to_out(user: User) -> UserOut:
    return UserOut(
        id=user.id,
        username=user.username,
        nickname=user.nickname,
        phone=user.phone,
        email=user.email,
        dept_id=user.dept_id,
        status=user.status,
        is_superuser=user.is_superuser,
        created_at=user.created_at,
        role_ids=sorted(r.id for r in user.roles),
    )


async def get_user(db: AsyncSession, user_id: int) -> User:
    user = (
        await db.execute(select(User).where(User.id == user_id).options(selectinload(User.roles)))
    ).scalar_one_or_none()
    if user is None:
        raise BizError("用户不存在", 404)
    return user


async def list_users(
    db: AsyncSession, *, username: str | None, status: int | None, offset: int, limit: int
) -> tuple[list[User], int]:
    conds = []
    if username:
        conds.append(User.username.contains(username, autoescape=True))
    if status is not None:
        conds.append(User.status == status)
    total = (await db.execute(select(func.count()).select_from(User).where(*conds))).scalar_one()
    rows = (
        await db.execute(
            select(User)
            .where(*conds)
            .options(selectinload(User.roles))
            .order_by(User.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars()
    return list(rows), total


async def create_user(db: AsyncSession, data: UserCreate) -> User:
    exists = (await db.execute(select(User.id).where(User.username == data.username))).first()
    if exists:
        raise BizError("用户名已存在")
    user = User(
        **data.model_dump(exclude={"password"}),
        password_hash=hash_password(data.password),
        roles=[],
    )
    db.add(user)
    await db.commit()
    await db.refresh(user, ["id", "created_at"])  # server-side default; avoid lazy load in to_out
    return user


async def update_user(db: AsyncSession, user_id: int, data: UserUpdate) -> User:
    user = await get_user(db, user_id)
    for k, v in data.model_dump().items():
        setattr(user, k, v)
    await db.commit()
    return user


def _guard_delete_or_disable(actor: User, target: User) -> None:
    if target.id == actor.id:
        raise BizError("不能删除或停用当前登录账号")
    if target.is_superuser:
        raise BizError("不能删除或停用超级管理员")


async def delete_user(db: AsyncSession, actor: User, user_id: int) -> None:
    user = await get_user(db, user_id)
    _guard_delete_or_disable(actor, user)
    await db.delete(user)
    await db.commit()


async def set_status(db: AsyncSession, actor: User, user_id: int, status: int) -> User:
    user = await get_user(db, user_id)
    if status == 0:
        _guard_delete_or_disable(actor, user)
    user.status = status
    await db.commit()
    return user


def _guard_superuser_credentials(actor: User, target: User) -> None:
    if target.is_superuser and not actor.is_superuser:
        raise BizError("不能修改超级管理员的密码或角色")


async def reset_password(db: AsyncSession, actor: User, user_id: int, password: str) -> None:
    user = await get_user(db, user_id)
    _guard_superuser_credentials(actor, user)
    user.password_hash = hash_password(password)
    user.token_version += 1
    await db.commit()


async def assign_roles(db: AsyncSession, actor: User, user_id: int, role_ids: list[int]) -> User:
    user = await get_user(db, user_id)
    _guard_superuser_credentials(actor, user)
    ids = set(role_ids)
    roles = list((await db.execute(select(Role).where(Role.id.in_(ids)))).scalars()) if ids else []
    if len(roles) != len(ids):
        raise BizError("角色不存在")
    user.roles = roles
    await db.commit()
    return user
