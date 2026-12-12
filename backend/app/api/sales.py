from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import Pagination, require_perm
from app.models import User
from app.schemas.common import Page
from app.schemas.sales import (
    ReturnableItemOut,
    SalesOrderIn,
    SalesOrderOut,
    SalesReturnIn,
    SalesReturnOut,
)
from app.services import sales as svc

router = APIRouter()


@router.get(
    "/orders",
    response_model=Page[SalesOrderOut],
    dependencies=[Depends(require_perm("sales:order:list"))],
)
async def list_orders(
    page: Annotated[Pagination, Depends()],
    keyword: Annotated[str | None, Query()] = None,
    customer_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[int | None, Query(ge=0, le=1)] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[SalesOrderOut]:
    items, total = await svc.list_orders(
        db,
        keyword=keyword,
        customer_id=customer_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        offset=page.offset,
        limit=page.limit,
    )
    return Page(items=items, total=total)


@router.post("/orders", status_code=201, response_model=SalesOrderOut)
async def create_order(
    body: SalesOrderIn,
    user: User = Depends(require_perm("sales:order:add")),
    db: AsyncSession = Depends(get_db),
) -> SalesOrderOut:
    return await svc.create_order(db, body, user.id)


@router.get(
    "/orders/{order_id}",
    response_model=SalesOrderOut,
    dependencies=[Depends(require_perm("sales:order:list"))],
)
async def get_order(order_id: int, db: AsyncSession = Depends(get_db)) -> SalesOrderOut:
    return await svc.get_order(db, order_id)


@router.put(
    "/orders/{order_id}",
    response_model=SalesOrderOut,
    dependencies=[Depends(require_perm("sales:order:edit"))],
)
async def update_order(
    order_id: int, body: SalesOrderIn, db: AsyncSession = Depends(get_db)
) -> SalesOrderOut:
    return await svc.update_order(db, order_id, body)


@router.delete(
    "/orders/{order_id}",
    status_code=204,
    dependencies=[Depends(require_perm("sales:order:edit"))],
)
async def delete_order(order_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.delete_order(db, order_id)
    return Response(status_code=204)


@router.post("/orders/{order_id}/audit", response_model=SalesOrderOut)
async def audit_order(
    order_id: int,
    user: User = Depends(require_perm("sales:order:audit")),
    db: AsyncSession = Depends(get_db),
) -> SalesOrderOut:
    return await svc.audit_order(db, order_id, user.id)


@router.get(
    "/orders/{order_id}/returnable",
    response_model=list[ReturnableItemOut],
    dependencies=[Depends(require_perm("sales:order:list", "sales:return:add"))],
)
async def list_returnable(
    order_id: int, db: AsyncSession = Depends(get_db)
) -> list[ReturnableItemOut]:
    return await svc.list_returnable(db, order_id)


@router.get(
    "/returns",
    response_model=Page[SalesReturnOut],
    dependencies=[Depends(require_perm("sales:return:list"))],
)
async def list_returns(
    page: Annotated[Pagination, Depends()],
    keyword: Annotated[str | None, Query()] = None,
    customer_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[int | None, Query(ge=0, le=1)] = None,
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[SalesReturnOut]:
    items, total = await svc.list_returns(
        db,
        keyword=keyword,
        customer_id=customer_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        offset=page.offset,
        limit=page.limit,
    )
    return Page(items=items, total=total)


@router.post("/returns", status_code=201, response_model=SalesReturnOut)
async def create_return(
    body: SalesReturnIn,
    user: User = Depends(require_perm("sales:return:add")),
    db: AsyncSession = Depends(get_db),
) -> SalesReturnOut:
    return await svc.create_return(db, body, user.id)


@router.get(
    "/returns/{return_id}",
    response_model=SalesReturnOut,
    dependencies=[Depends(require_perm("sales:return:list"))],
)
async def get_return(return_id: int, db: AsyncSession = Depends(get_db)) -> SalesReturnOut:
    return await svc.get_return(db, return_id)


@router.put(
    "/returns/{return_id}",
    response_model=SalesReturnOut,
    dependencies=[Depends(require_perm("sales:return:edit"))],
)
async def update_return(
    return_id: int, body: SalesReturnIn, db: AsyncSession = Depends(get_db)
) -> SalesReturnOut:
    return await svc.update_return(db, return_id, body)


@router.delete(
    "/returns/{return_id}",
    status_code=204,
    dependencies=[Depends(require_perm("sales:return:edit"))],
)
async def delete_return(return_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.delete_return(db, return_id)
    return Response(status_code=204)


@router.post("/returns/{return_id}/audit", response_model=SalesReturnOut)
async def audit_return(
    return_id: int,
    user: User = Depends(require_perm("sales:return:audit")),
    db: AsyncSession = Depends(get_db),
) -> SalesReturnOut:
    return await svc.audit_return(db, return_id, user.id)
