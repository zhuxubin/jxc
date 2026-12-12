from functools import lru_cache

from sqlalchemy import URL
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env", ".env"), env_file_encoding="utf-8", extra="ignore"
    )

    MYSQL_HOST: str = "127.0.0.1"
    MYSQL_PORT: int = 3306
    MYSQL_USER: str = "jxc"
    MYSQL_PASSWORD: str = ""
    MYSQL_DATABASE: str = "jxc"
    JWT_SECRET: str = ""
    JWT_EXPIRE_MINUTES: int = 480
    ADMIN_INITIAL_PASSWORD: str = "admin123"
    ARK_API_KEY: str = ""
    ARK_BASE_URL: str = "https://ark.cn-beijing.volces.com/api/v3"
    ARK_MODEL: str = ""
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_BASE_URL: str = "http://localhost:3000"
    LANGFUSE_TRACING_ENABLED: bool = True

    @property
    def database_url(self) -> str:
        return URL.create(
            "mysql+asyncmy",
            username=self.MYSQL_USER,
            password=self.MYSQL_PASSWORD or None,
            host=self.MYSQL_HOST,
            port=self.MYSQL_PORT,
            database=self.MYSQL_DATABASE,
            query={"charset": "utf8mb4"},
        ).render_as_string(hide_password=False)


JWT_SECRET_PLACEHOLDER = "change-me-to-a-random-string-of-32-bytes-or-more"
JWT_SECRET_HINT = (
    "请生成随机密钥并写入 .env 的 JWT_SECRET / Generate one with: "
    'python3 -c "import secrets;print(secrets.token_urlsafe(48))"'
)


def validate_jwt_secret(secret: str) -> None:
    """Refuse empty, placeholder or too-short (<32 bytes) JWT secrets."""
    if not secret or secret == JWT_SECRET_PLACEHOLDER:
        raise RuntimeError(f"JWT_SECRET 未设置或仍是 .env.example 中的占位值，拒绝启动。{JWT_SECRET_HINT}")
    if len(secret.encode("utf-8")) < 32:
        raise RuntimeError(f"JWT_SECRET 长度不足 32 字节，拒绝启动。{JWT_SECRET_HINT}")


@lru_cache
def get_settings() -> Settings:
    return Settings()
