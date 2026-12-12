from datetime import UTC, datetime, timedelta

import bcrypt
import jwt

from app.core.config import get_settings
from app.core.errors import BizError

ALGORITHM = "HS256"
INVALID_TOKEN_MSG = "登录已失效，请重新登录"


def hash_password(raw: str) -> str:
    return bcrypt.hashpw(raw.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(raw.encode("utf-8"), hashed.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user_id: int, token_version: int) -> str:
    settings = get_settings()
    exp = datetime.now(UTC) + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "ver": token_version, "exp": exp}
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=ALGORITHM)


def decode_access_token(token: str) -> tuple[int, int]:
    try:
        payload = jwt.decode(token, get_settings().JWT_SECRET, algorithms=[ALGORITHM])
        user_id = int(payload["sub"])
        ver = payload["ver"]
        if not isinstance(ver, int) or isinstance(ver, bool):
            raise ValueError("bad ver")
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as e:
        raise BizError(INVALID_TOKEN_MSG, 401) from e
    return user_id, ver
