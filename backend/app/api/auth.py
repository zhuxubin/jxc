from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.errors import BizError
from app.core.security import create_access_token, hash_password, verify_password
from app.models import User
from app.schemas.auth import ChangePasswordIn, LoginIn, MeOut, MeUser, TokenOut
from app.services.permission import get_user_menu_tree, get_user_perms

router = APIRouter()


@router.post("/login", response_model=TokenOut)
async def login(body: LoginIn, db: AsyncSession = Depends(get_db)) -> TokenOut:
    user = (await db.execute(select(User).where(User.username == body.username))).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise BizError("用户名或密码错误", 400)
    if user.status != 1:
        raise BizError("账号已停用", 400)
    return TokenOut(access_token=create_access_token(user.id, user.token_version))


@router.put("/password", status_code=204)
async def change_password(
    body: ChangePasswordIn,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    if not verify_password(body.old_password, user.password_hash):
        raise BizError("原密码错误", 400)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    await db.commit()
    return Response(status_code=204)


@router.get("/me", response_model=MeOut)
async def me(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)) -> MeOut:
    return MeOut(
        user=MeUser(id=user.id, username=user.username, nickname=user.nickname, is_superuser=user.is_superuser),
        perms=sorted(await get_user_perms(db, user)),
        menus=await get_user_menu_tree(db, user),
    )
