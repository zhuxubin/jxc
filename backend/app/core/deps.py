from collections.abc import Awaitable, Callable

from fastapi import Depends, Query
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.errors import BizError
from app.core.security import INVALID_TOKEN_MSG, decode_access_token
from app.models import User
from app.services.permission import get_user_perms

bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    token: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if token is None:
        raise BizError(INVALID_TOKEN_MSG, 401)
    user_id, ver = decode_access_token(token.credentials)
    user = await db.get(User, user_id)
    if user is None or user.status != 1 or user.token_version != ver:
        raise BizError(INVALID_TOKEN_MSG, 401)
    return user


def require_perm(*codes: str) -> Callable[..., Awaitable[User]]:
    """Dependency factory: superuser passes; others need any one of codes."""

    async def checker(
        user: User = Depends(get_current_user),
        db: AsyncSession = Depends(get_db),
    ) -> User:
        if user.is_superuser:
            return user
        if not set(codes) & await get_user_perms(db, user):
            raise BizError("没有操作权限", 403)
        return user

    return checker


class Pagination:
    """Query-param dependency: ?page=1&page_size=20."""

    def __init__(self, page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)) -> None:
        self.page = page
        self.page_size = page_size

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size

    @property
    def limit(self) -> int:
        return self.page_size
