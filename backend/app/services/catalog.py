from collections.abc import Sequence

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BizError
from app.models import (
    Category,
    Customer,
    Product,
    PurchaseOrder,
    PurchaseReturn,
    SalesOrder,
    SalesReturn,
    Supplier,
    Warehouse,
)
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


def to_category(row: Category) -> CategoryOut:
    return CategoryOut(
        id=row.id,
        name=row.name,
        parent_id=row.parent_id,
        sort=row.sort,
        status=row.status,
    )


def build_tree(rows: Sequence[Category]) -> list[CategoryOut]:
    """Build a sorted category tree; nodes whose parent is absent from rows are dropped."""
    nodes = {row.id: to_category(row) for row in rows}
    roots: list[CategoryOut] = []
    for node in nodes.values():
        if node.parent_id == 0:
            roots.append(node)
        elif node.parent_id in nodes:
            nodes[node.parent_id].children.append(node)

    def sort_rec(items: list[CategoryOut]) -> None:
        items.sort(key=lambda n: (n.sort, n.id))
        for n in items:
            sort_rec(n.children)

    sort_rec(roots)
    return roots


async def list_categories(db: AsyncSession) -> list[CategoryOut]:
    rows = (await db.execute(select(Category).order_by(Category.sort, Category.id))).scalars().all()
    return build_tree(rows)


async def _get_category(db: AsyncSession, category_id: int) -> Category:
    row = (await db.execute(select(Category).where(Category.id == category_id))).scalar_one_or_none()
    if row is None:
        raise BizError("分类不存在", 404)
    return row


async def _validate_category_parent(db: AsyncSession, parent_id: int, self_id: int | None) -> None:
    if parent_id == 0:
        return
    if (await db.execute(select(Category.id).where(Category.id == parent_id))).first() is None:
        raise BizError("上级分类不存在")
    if self_id is not None:
        await _check_cycle(db, self_id, parent_id)


async def _check_cycle(db: AsyncSession, self_id: int, new_parent_id: int) -> None:
    parents = dict((await db.execute(select(Category.id, Category.parent_id))).all())
    cur, seen = new_parent_id, set()
    while cur != 0 and cur not in seen:
        if cur == self_id:
            raise BizError("上级分类不能是自身或其下级")
        seen.add(cur)
        cur = parents.get(cur, 0)


async def create_category(db: AsyncSession, data: CategoryIn) -> Category:
    await _validate_category_parent(db, data.parent_id, None)
    row = Category(**data.model_dump())
    db.add(row)
    await db.commit()
    await db.refresh(row, ["id"])
    return row


async def update_category(db: AsyncSession, category_id: int, data: CategoryIn) -> Category:
    row = await _get_category(db, category_id)
    await _validate_category_parent(db, data.parent_id, category_id)
    for k, v in data.model_dump().items():
        setattr(row, k, v)
    await db.commit()
    return row


async def delete_category(db: AsyncSession, category_id: int) -> None:
    row = await _get_category(db, category_id)
    child = (await db.execute(select(Category.id).where(Category.parent_id == category_id).limit(1))).first()
    if child:
        raise BizError("该分类下还有子分类", 400)
    product = (await db.execute(select(Product.id).where(Product.category_id == category_id).limit(1))).first()
    if product:
        raise BizError("该分类下还有商品", 400)
    await db.delete(row)
    await db.commit()


def to_supplier(row: Supplier) -> SupplierOut:
    return SupplierOut(
        id=row.id,
        name=row.name,
        contact=row.contact,
        phone=row.phone,
        address=row.address,
        remark=row.remark,
        status=row.status,
        created_at=row.created_at,
    )


async def list_suppliers(
    db: AsyncSession, *, name: str | None, status: int | None, offset: int, limit: int
) -> tuple[list[Supplier], int]:
    conds = []
    if name:
        conds.append(Supplier.name.contains(name, autoescape=True))
    if status is not None:
        conds.append(Supplier.status == status)
    total = (await db.execute(select(func.count()).select_from(Supplier).where(*conds))).scalar_one()
    rows = (
        await db.execute(
            select(Supplier).where(*conds).order_by(Supplier.id.desc()).offset(offset).limit(limit)
        )
    ).scalars()
    return list(rows), total


async def _get_supplier(db: AsyncSession, supplier_id: int) -> Supplier:
    row = (await db.execute(select(Supplier).where(Supplier.id == supplier_id))).scalar_one_or_none()
    if row is None:
        raise BizError("供应商不存在", 404)
    return row


async def _check_supplier_name(db: AsyncSession, name: str, self_id: int | None) -> None:
    q = select(Supplier.id).where(Supplier.name == name)
    if self_id is not None:
        q = q.where(Supplier.id != self_id)
    if (await db.execute(q)).first():
        raise BizError("供应商名称已存在", 400)


async def create_supplier(db: AsyncSession, data: SupplierIn) -> Supplier:
    await _check_supplier_name(db, data.name, None)
    row = Supplier(**data.model_dump())
    db.add(row)
    await db.commit()
    await db.refresh(row, ["id", "created_at"])
    return row


async def update_supplier(db: AsyncSession, supplier_id: int, data: SupplierIn) -> Supplier:
    row = await _get_supplier(db, supplier_id)
    await _check_supplier_name(db, data.name, supplier_id)
    for k, v in data.model_dump().items():
        setattr(row, k, v)
    await db.commit()
    return row


async def delete_supplier(db: AsyncSession, supplier_id: int) -> None:
    row = await _get_supplier(db, supplier_id)
    order = (
        await db.execute(select(PurchaseOrder.id).where(PurchaseOrder.supplier_id == supplier_id).limit(1))
    ).first()
    if order is None:
        order = (
            await db.execute(select(PurchaseReturn.id).where(PurchaseReturn.supplier_id == supplier_id).limit(1))
        ).first()
    if order is not None:
        raise BizError("该供应商已被单据引用，请改为停用", 400)
    await db.delete(row)
    await db.commit()


def to_customer(row: Customer) -> CustomerOut:
    return CustomerOut(
        id=row.id,
        name=row.name,
        phone=row.phone,
        remark=row.remark,
        status=row.status,
        created_at=row.created_at,
    )


async def list_customers(
    db: AsyncSession, *, name: str | None, status: int | None, offset: int, limit: int
) -> tuple[list[Customer], int]:
    conds = []
    if name:
        conds.append(Customer.name.contains(name, autoescape=True))
    if status is not None:
        conds.append(Customer.status == status)
    total = (await db.execute(select(func.count()).select_from(Customer).where(*conds))).scalar_one()
    rows = (
        await db.execute(
            select(Customer).where(*conds).order_by(Customer.id.desc()).offset(offset).limit(limit)
        )
    ).scalars()
    return list(rows), total


async def _get_customer(db: AsyncSession, customer_id: int) -> Customer:
    row = (await db.execute(select(Customer).where(Customer.id == customer_id))).scalar_one_or_none()
    if row is None:
        raise BizError("客户不存在", 404)
    return row


async def _check_customer_name(db: AsyncSession, name: str, self_id: int | None) -> None:
    q = select(Customer.id).where(Customer.name == name)
    if self_id is not None:
        q = q.where(Customer.id != self_id)
    if (await db.execute(q)).first():
        raise BizError("客户名称已存在", 400)


async def create_customer(db: AsyncSession, data: CustomerIn) -> Customer:
    await _check_customer_name(db, data.name, None)
    row = Customer(**data.model_dump())
    db.add(row)
    await db.commit()
    await db.refresh(row, ["id", "created_at"])
    return row


async def update_customer(db: AsyncSession, customer_id: int, data: CustomerIn) -> Customer:
    row = await _get_customer(db, customer_id)
    await _check_customer_name(db, data.name, customer_id)
    for k, v in data.model_dump().items():
        setattr(row, k, v)
    await db.commit()
    return row


async def delete_customer(db: AsyncSession, customer_id: int) -> None:
    row = await _get_customer(db, customer_id)
    order = (
        await db.execute(select(SalesOrder.id).where(SalesOrder.customer_id == customer_id).limit(1))
    ).first()
    if order is None:
        order = (
            await db.execute(select(SalesReturn.id).where(SalesReturn.customer_id == customer_id).limit(1))
        ).first()
    if order is not None:
        raise BizError("该客户已被单据引用，请改为停用", 400)
    await db.delete(row)
    await db.commit()


def to_warehouse(row: Warehouse) -> WarehouseOut:
    return WarehouseOut(
        id=row.id,
        name=row.name,
        code=row.code,
        is_default=row.is_default,
        status=row.status,
        created_at=row.created_at,
    )


async def list_warehouses(db: AsyncSession) -> list[WarehouseOut]:
    rows = (await db.execute(select(Warehouse).order_by(Warehouse.id))).scalars().all()
    return [to_warehouse(row) for row in rows]


async def _get_warehouse(db: AsyncSession, warehouse_id: int) -> Warehouse:
    row = (await db.execute(select(Warehouse).where(Warehouse.id == warehouse_id))).scalar_one_or_none()
    if row is None:
        raise BizError("仓库不存在", 404)
    return row


async def _check_warehouse_unique(db: AsyncSession, data: WarehouseIn, self_id: int | None) -> None:
    q = select(Warehouse.id).where(Warehouse.name == data.name)
    if self_id is not None:
        q = q.where(Warehouse.id != self_id)
    if (await db.execute(q)).first():
        raise BizError("仓库名称已存在", 400)
    q = select(Warehouse.id).where(Warehouse.code == data.code)
    if self_id is not None:
        q = q.where(Warehouse.id != self_id)
    if (await db.execute(q)).first():
        raise BizError("仓库编码已存在", 400)


async def _clear_default(db: AsyncSession, self_id: int | None) -> None:
    q = update(Warehouse).where(Warehouse.is_default == 1).values(is_default=0)
    if self_id is not None:
        q = q.where(Warehouse.id != self_id)
    await db.execute(q)


async def create_warehouse(db: AsyncSession, data: WarehouseIn) -> Warehouse:
    enabled = (await db.execute(select(Warehouse.id).where(Warehouse.status == 1).limit(1))).first()
    if enabled:
        raise BizError("当前版本仅支持单仓库", 400)
    await _check_warehouse_unique(db, data, None)
    if data.is_default == 1:
        await _clear_default(db, None)
    row = Warehouse(**data.model_dump())
    db.add(row)
    await db.commit()
    await db.refresh(row, ["id", "created_at"])
    return row


async def update_warehouse(db: AsyncSession, warehouse_id: int, data: WarehouseIn) -> Warehouse:
    row = await _get_warehouse(db, warehouse_id)
    if data.status == 1:
        other = (
            await db.execute(
                select(Warehouse.id)
                .where(Warehouse.id != warehouse_id, Warehouse.status == 1)
                .limit(1)
            )
        ).first()
        if other:
            raise BizError("当前版本仅支持单仓库", 400)
    await _check_warehouse_unique(db, data, warehouse_id)
    if data.is_default == 1:
        await _clear_default(db, warehouse_id)
    for k, v in data.model_dump().items():
        setattr(row, k, v)
    await db.commit()
    return row


async def category_options(db: AsyncSession) -> list[OptionOut]:
    rows = (
        await db.execute(
            select(Category.id, Category.name)
            .where(Category.status == 1)
            .order_by(Category.sort, Category.id)
        )
    ).all()
    return [OptionOut(id=row.id, name=row.name) for row in rows]


async def supplier_options(db: AsyncSession) -> list[OptionOut]:
    rows = (
        await db.execute(
            select(Supplier.id, Supplier.name).where(Supplier.status == 1).order_by(Supplier.id)
        )
    ).all()
    return [OptionOut(id=row.id, name=row.name) for row in rows]


async def customer_options(db: AsyncSession) -> list[OptionOut]:
    rows = (
        await db.execute(
            select(Customer.id, Customer.name).where(Customer.status == 1).order_by(Customer.id)
        )
    ).all()
    return [OptionOut(id=row.id, name=row.name) for row in rows]


async def warehouse_options(db: AsyncSession) -> list[OptionOut]:
    rows = (
        await db.execute(
            select(Warehouse.id, Warehouse.name).where(Warehouse.status == 1).order_by(Warehouse.id)
        )
    ).all()
    return [OptionOut(id=row.id, name=row.name) for row in rows]
