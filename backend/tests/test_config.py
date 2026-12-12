import pytest
from sqlalchemy.engine import make_url

from app.core.config import JWT_SECRET_PLACEHOLDER, Settings, validate_jwt_secret


@pytest.mark.parametrize("secret", ["", JWT_SECRET_PLACEHOLDER, "short", "x" * 31])
def test_jwt_secret_rejected(secret: str) -> None:
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        validate_jwt_secret(secret)


def test_jwt_secret_accepted() -> None:
    validate_jwt_secret("x" * 32)


def test_database_url_escapes_password() -> None:
    s = Settings(MYSQL_PASSWORD="p@ss:w/rd#1", MYSQL_HOST="h", MYSQL_PORT=3307, _env_file=None)
    url = s.database_url
    assert "p@ss:w/rd#1" not in url
    assert "p%40ss%3Aw%2Frd%231" in url
    assert url.startswith("mysql+asyncmy://") and "@h:3307/" in url
    assert make_url(url).password == "p@ss:w/rd#1"
