from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import Pagination, require_perm
from app.models import User
from app.schemas.common import Page
from app.schemas.stock_check import StockCheckIn, StockCheckOut, StockListOut, StockLogOut
from app.services import stock_check as svc

router = APIRouter()


@router.get(
    "",
    response_model=Page[StockListOut],
    dependencies=[Depends(require_perm("stock:stock:list"))],
)
async def list_stock(
    page: Annotated[Pagination, Depends()],
    keyword: Annotated[str | None, Query()] = None,
    category_id: Annotated[int | None, Query(ge=1)] = None,
    below_lower: Annotated[bool, Query()] = False,
    db: AsyncSession = Depends(get_db),
) -> Page[StockListOut]:
    items, total = await svc.list_stock(
        db,
        keyword=keyword,
        category_id=category_id,
        below_lower=below_lower,
        offset=page.offset,
        limit=page.limit,
    )
    return Page(items=items, total=total)


@router.get(
    "/logs",
    response_model=Page[StockLogOut],
    dependencies=[Depends(require_perm("stock:log:list"))],
)
async def list_logs(
    page: Annotated[Pagination, Depends()],
    sku_id: Annotated[int | None, Query(ge=1)] = None,
    biz_type: Annotated[str | None, Query(max_length=16)] = None,
    biz_no: Annotated[str | None, Query(max_length=32)] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[StockLogOut]:
    items, total = await svc.list_logs(
        db,
        sku_id=sku_id,
        biz_type=biz_type,
        biz_no=biz_no,
        start_date=start_date,
        end_date=end_date,
        offset=page.offset,
        limit=page.limit,
    )
    return Page(items=items, total=total)


@router.get(
    "/checks",
    response_model=Page[StockCheckOut],
    dependencies=[Depends(require_perm("stock:check:list"))],
)
async def list_checks(
    page: Annotated[Pagination, Depends()],
    keyword: Annotated[str | None, Query()] = None,
    status: Annotated[int | None, Query(ge=0, le=1)] = None,
    check_type: Annotated[int | None, Query(ge=0, le=1)] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[StockCheckOut]:
    items, total = await svc.list_checks(
        db,
        keyword=keyword,
        status=status,
        check_type=check_type,
        start_date=start_date,
        end_date=end_date,
        offset=page.offset,
        limit=page.limit,
    )
    return Page(items=items, total=total)


@router.post("/checks", status_code=201, response_model=StockCheckOut)
async def create_check(
    body: StockCheckIn,
    user: User = Depends(require_perm("stock:check:add")),
    db: AsyncSession = Depends(get_db),
) -> StockCheckOut:
    return await svc.create_check(db, body, user.id)


@router.get(
    "/checks/{check_id}",
    response_model=StockCheckOut,
    dependencies=[Depends(require_perm("stock:check:list"))],
)
async def get_check(check_id: int, db: AsyncSession = Depends(get_db)) -> StockCheckOut:
    return await svc.get_check(db, check_id)


@router.put(
    "/checks/{check_id}",
    response_model=StockCheckOut,
    dependencies=[Depends(require_perm("stock:check:edit"))],
)
async def update_check(
    check_id: int, body: StockCheckIn, db: AsyncSession = Depends(get_db)
) -> StockCheckOut:
    return await svc.update_check(db, check_id, body)


@router.delete(
    "/checks/{check_id}",
    status_code=204,
    dependencies=[Depends(require_perm("stock:check:edit"))],
)
async def delete_check(check_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.delete_check(db, check_id)
    return Response(status_code=204)


@router.post("/checks/{check_id}/audit", response_model=StockCheckOut)
async def audit_check(
    check_id: int,
    user: User = Depends(require_perm("stock:check:audit")),
    db: AsyncSession = Depends(get_db),
) -> StockCheckOut:
    return await svc.audit_check(db, check_id, user.id)
