from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from app.agent.tracing import shutdown_tracing
from app.api import auth, catalog, chat, menus, product, purchase, report, roles, sales, stock, users
from app.core.config import get_settings, validate_jwt_secret
from app.core.errors import BizError

# MySQL 外键错误码：ER_ROW_IS_REFERENCED_2（删除被引用）/ ER_NO_REFERENCED_ROW_2（引用不存在）
FK_ERROR_CODES = {1451, 1452}


def _is_fk_violation(exc: IntegrityError) -> bool:
    args = getattr(exc.orig, "args", ())
    code = args[0] if args else None
    return code in FK_ERROR_CODES or "foreign key" in str(exc.orig).lower()


def create_app() -> FastAPI:
    validate_jwt_secret(get_settings().JWT_SECRET)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        # 把队列里剩余的追踪数据发完，再停止 Langfuse 后台线程
        shutdown_tracing()

    app = FastAPI(title="jxc", lifespan=lifespan)

    @app.exception_handler(BizError)
    async def biz_error_handler(request: Request, exc: BizError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(IntegrityError)
    async def integrity_error_handler(request: Request, exc: IntegrityError) -> JSONResponse:
        if _is_fk_violation(exc):
            return JSONResponse(
                status_code=400,
                content={"detail": "该数据已被其他单据引用，请改为停用或调整关联数据"},
            )
        # 其余完整性错误属于程序/数据问题，保持 500，不伪装成业务校验失败
        return JSONResponse(status_code=500, content={"detail": "数据完整性校验失败"})

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        field = str(errors[0]["loc"][-1]) if errors and errors[0]["loc"] else ""
        return JSONResponse(status_code=422, content={"detail": f"请求参数有误：{field}"})

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
    app.include_router(users.router, prefix="/api/system/users", tags=["users"])
    app.include_router(roles.router, prefix="/api/system/roles", tags=["roles"])
    app.include_router(menus.router, prefix="/api/system/menus", tags=["menus"])
    app.include_router(catalog.router, prefix="/api/base", tags=["base"])
    app.include_router(product.router, prefix="/api/base", tags=["base"])
    app.include_router(purchase.router, prefix="/api/purchase", tags=["purchase"])
    app.include_router(sales.router, prefix="/api/sales", tags=["sales"])
    app.include_router(stock.router, prefix="/api/stock", tags=["stock"])
    app.include_router(report.router, prefix="/api/reports", tags=["reports"])
    app.include_router(chat.router, prefix="/api/chat", tags=["chat"])

    return app


app = create_app()
