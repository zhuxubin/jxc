from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import require_perm
from app.schemas.report import DaySalesRow, InoutRow, SkuSalesRow
from app.services import report as svc

router = APIRouter()


@router.get(
    "/inout",
    response_model=list[InoutRow],
    dependencies=[Depends(require_perm("report:inout:list"))],
)
async def inout_report(
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    category_id: Annotated[int | None, Query(ge=1)] = None,
    keyword: Annotated[str | None, Query(max_length=64)] = None,
    db: AsyncSession = Depends(get_db),
) -> list[InoutRow]:
    return await svc.inout_report(
        db,
        start_date=start_date,
        end_date=end_date,
        category_id=category_id,
        keyword=keyword,
    )


@router.get(
    "/sales",
    response_model=list[DaySalesRow | SkuSalesRow],
    dependencies=[Depends(require_perm("report:sales:list"))],
)
async def sales_report(
    start_date: Annotated[date | None, Query()] = None,
    end_date: Annotated[date | None, Query()] = None,
    group_by: Annotated[Literal["day", "sku"], Query()] = "day",
    db: AsyncSession = Depends(get_db),
) -> list[DaySalesRow] | list[SkuSalesRow]:
    return await svc.sales_report(
        db,
        start_date=start_date,
        end_date=end_date,
        group_by=group_by,
    )
