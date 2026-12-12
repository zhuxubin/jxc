from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db
from app.core.deps import Pagination, get_current_user, require_perm
from app.schemas.catalog import (
    CategoryIn,
    CategoryOut,
    CustomerIn,
    CustomerOut,
    OptionOut,
    SupplierIn,
    SupplierOut,
    WarehouseIn,
    WarehouseOut,
)
from app.schemas.common import Page
from app.services import catalog as svc

router = APIRouter()


@router.get("/categories", response_model=list[CategoryOut], dependencies=[Depends(require_perm("base:category:list"))])
async def list_categories(db: AsyncSession = Depends(get_db)) -> list[CategoryOut]:
    return await svc.list_categories(db)


@router.post(
    "/categories",
    status_code=201,
    response_model=CategoryOut,
    dependencies=[Depends(require_perm("base:category:add"))],
)
async def create_category(body: CategoryIn, db: AsyncSession = Depends(get_db)) -> CategoryOut:
    return svc.to_category(await svc.create_category(db, body))


@router.put(
    "/categories/{category_id}",
    response_model=CategoryOut,
    dependencies=[Depends(require_perm("base:category:edit"))],
)
async def update_category(category_id: int, body: CategoryIn, db: AsyncSession = Depends(get_db)) -> CategoryOut:
    return svc.to_category(await svc.update_category(db, category_id, body))


@router.delete(
    "/categories/{category_id}",
    status_code=204,
    dependencies=[Depends(require_perm("base:category:delete"))],
)
async def delete_category(category_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.delete_category(db, category_id)
    return Response(status_code=204)


@router.get("/suppliers", response_model=Page[SupplierOut], dependencies=[Depends(require_perm("base:supplier:list"))])
async def list_suppliers(
    page: Annotated[Pagination, Depends()],
    name: Annotated[str | None, Query()] = None,
    status: Annotated[int | None, Query(ge=0, le=1)] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[SupplierOut]:
    rows, total = await svc.list_suppliers(
        db, name=name, status=status, offset=page.offset, limit=page.limit
    )
    return Page(items=[svc.to_supplier(row) for row in rows], total=total)


@router.post(
    "/suppliers",
    status_code=201,
    response_model=SupplierOut,
    dependencies=[Depends(require_perm("base:supplier:add"))],
)
async def create_supplier(body: SupplierIn, db: AsyncSession = Depends(get_db)) -> SupplierOut:
    return svc.to_supplier(await svc.create_supplier(db, body))


@router.put(
    "/suppliers/{supplier_id}",
    response_model=SupplierOut,
    dependencies=[Depends(require_perm("base:supplier:edit"))],
)
async def update_supplier(supplier_id: int, body: SupplierIn, db: AsyncSession = Depends(get_db)) -> SupplierOut:
    return svc.to_supplier(await svc.update_supplier(db, supplier_id, body))


@router.delete(
    "/suppliers/{supplier_id}",
    status_code=204,
    dependencies=[Depends(require_perm("base:supplier:delete"))],
)
async def delete_supplier(supplier_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.delete_supplier(db, supplier_id)
    return Response(status_code=204)


@router.get("/customers", response_model=Page[CustomerOut], dependencies=[Depends(require_perm("base:customer:list"))])
async def list_customers(
    page: Annotated[Pagination, Depends()],
    name: Annotated[str | None, Query()] = None,
    status: Annotated[int | None, Query(ge=0, le=1)] = None,
    db: AsyncSession = Depends(get_db),
) -> Page[CustomerOut]:
    rows, total = await svc.list_customers(
        db, name=name, status=status, offset=page.offset, limit=page.limit
    )
    return Page(items=[svc.to_customer(row) for row in rows], total=total)


@router.post(
    "/customers",
    status_code=201,
    response_model=CustomerOut,
    dependencies=[Depends(require_perm("base:customer:add"))],
)
async def create_customer(body: CustomerIn, db: AsyncSession = Depends(get_db)) -> CustomerOut:
    return svc.to_customer(await svc.create_customer(db, body))


@router.put(
    "/customers/{customer_id}",
    response_model=CustomerOut,
    dependencies=[Depends(require_perm("base:customer:edit"))],
)
async def update_customer(customer_id: int, body: CustomerIn, db: AsyncSession = Depends(get_db)) -> CustomerOut:
    return svc.to_customer(await svc.update_customer(db, customer_id, body))


@router.delete(
    "/customers/{customer_id}",
    status_code=204,
    dependencies=[Depends(require_perm("base:customer:delete"))],
)
async def delete_customer(customer_id: int, db: AsyncSession = Depends(get_db)) -> Response:
    await svc.delete_customer(db, customer_id)
    return Response(status_code=204)


@router.get(
    "/warehouses", response_model=list[WarehouseOut], dependencies=[Depends(require_perm("base:warehouse:list"))]
)
async def list_warehouses(db: AsyncSession = Depends(get_db)) -> list[WarehouseOut]:
    return await svc.list_warehouses(db)


@router.post(
    "/warehouses",
    status_code=201,
    response_model=WarehouseOut,
    dependencies=[Depends(require_perm("base:warehouse:add"))],
)
async def create_warehouse(body: WarehouseIn, db: AsyncSession = Depends(get_db)) -> WarehouseOut:
    return svc.to_warehouse(await svc.create_warehouse(db, body))


@router.put(
    "/warehouses/{warehouse_id}",
    response_model=WarehouseOut,
    dependencies=[Depends(require_perm("base:warehouse:edit"))],
)
async def update_warehouse(warehouse_id: int, body: WarehouseIn, db: AsyncSession = Depends(get_db)) -> WarehouseOut:
    return svc.to_warehouse(await svc.update_warehouse(db, warehouse_id, body))


@router.get("/options/categories", response_model=list[OptionOut], dependencies=[Depends(get_current_user)])
async def category_options(db: AsyncSession = Depends(get_db)) -> list[OptionOut]:
    return await svc.category_options(db)


@router.get("/options/suppliers", response_model=list[OptionOut], dependencies=[Depends(get_current_user)])
async def supplier_options(db: AsyncSession = Depends(get_db)) -> list[OptionOut]:
    return await svc.supplier_options(db)


@router.get("/options/customers", response_model=list[OptionOut], dependencies=[Depends(get_current_user)])
async def customer_options(db: AsyncSession = Depends(get_db)) -> list[OptionOut]:
    return await svc.customer_options(db)


@router.get("/options/warehouses", response_model=list[OptionOut], dependencies=[Depends(get_current_user)])
async def warehouse_options(db: AsyncSession = Depends(get_db)) -> list[OptionOut]:
    return await svc.warehouse_options(db)
