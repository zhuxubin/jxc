from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import Pagination, get_current_user, require_perm
from app.schemas.common import Page
from app.schemas.product import ProductIn, ProductOut, ProductStatusIn, SkuSearchOut
from app.services import product as svc

router = APIRouter()


@router.get("/products", response_model=Page[ProductOut], dependencies=[Depends(require_perm("base:product:list"))])
async def list_products(
    page: Annotated[Pagination, Depends()],
    keyword: Annotated[str | None, Query()] = None,
    category_id: Annotated[int | None, Query(ge=1)] = None,
    status: Annotated[int | None, Query(ge=0, le=1)] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[ProductOut]:
    rows, total = await svc.list_products(
        db,
        keyword=keyword,
        category_id=category_id,
        status=status,
        offset=page.offset,
        limit=page.limit,
    )
    return Page(items=[svc.to_product(row) for row in rows], total=total)


@router.post(
    "/products",
    status_code=201,
    response_model=ProductOut,
    dependencies=[Depends(require_perm("base:product:add"))],
)
async def create_product(body: ProductIn, db: AsyncSession = Depends(get_db)) -> ProductOut:
    return await svc.create_product(db, body)


@router.get(
    "/products/{product_id}",
    response_model=ProductOut,
    dependencies=[Depends(require_perm("base:product:list"))],
)
async def get_product(product_id: int, db: AsyncSession = Depends(get_db)) -> ProductOut:
    return await svc.get_product(db, product_id)


@router.put(
    "/products/{product_id}",
    response_model=ProductOut,
    dependencies=[Depends(require_perm("base:product:edit"))],
)
async def update_product(
    product_id: int, body: ProductIn, db: AsyncSession = Depends(get_db)
) -> ProductOut:
    return await svc.update_product(db, product_id, body)


@router.put(
    "/products/{product_id}/status",
    response_model=ProductOut,
    dependencies=[Depends(require_perm("base:product:status"))],
)
async def update_product_status(
    product_id: int, body: ProductStatusIn, db: AsyncSession = Depends(get_db)
) -> ProductOut:
    return await svc.update_product_status(db, product_id, body.status)


@router.get(
    "/skus/search", response_model=list[SkuSearchOut], dependencies=[Depends(get_current_user)]
)
async def search_skus(
    keyword: Annotated[str | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
) -> list[SkuSearchOut]:
    return await svc.search_skus(db, keyword=keyword)
