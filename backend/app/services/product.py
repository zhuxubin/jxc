from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import BizError
from app.models import (
    Category,
    Product,
    PurchaseOrderItem,
    PurchaseReturnItem,
    SalesOrderItem,
    SalesReturnItem,
    Sku,
    Stock,
    StockCheckItem,
    StockLog,
)
from app.schemas.product import ProductIn, ProductOut, SkuIn, SkuOut, SkuSearchOut


def to_sku(row: Sku) -> SkuOut:
    return SkuOut(
        id=row.id,
        code=row.code,
        spec=row.spec,
        barcode=row.barcode,
        purchase_unit=row.purchase_unit,
        purchase_ratio=float(row.purchase_ratio),
        purchase_price=float(row.purchase_price),
        retail_price=float(row.retail_price),
        stock_lower=float(row.stock_lower),
        status=row.status,
        created_at=row.created_at,
    )


def to_product(row: Product) -> ProductOut:
    return ProductOut(
        id=row.id,
        code=row.code,
        name=row.name,
        category_id=row.category_id,
        brand=row.brand,
        unit=row.unit,
        remark=row.remark,
        status=row.status,
        created_at=row.created_at,
        skus=[to_sku(sku) for sku in sorted(row.skus, key=lambda s: s.id)],
    )


def _product_fields(data: ProductIn) -> dict:
    return data.model_dump(exclude={"skus"})


def _sku_fields(data: SkuIn) -> dict:
    return data.model_dump(exclude={"id"})


async def list_products(
    db: AsyncSession,
    *,
    keyword: str | None,
    category_id: int | None,
    status: int | None,
    offset: int,
    limit: int,
) -> tuple[list[Product], int]:
    conds = []
    if keyword:
        conds.append(
            or_(
                Product.code.contains(keyword, autoescape=True),
                Product.name.contains(keyword, autoescape=True),
            )
        )
    if category_id is not None:
        conds.append(Product.category_id == category_id)
    if status is not None:
        conds.append(Product.status == status)
    total = (await db.execute(select(func.count()).select_from(Product).where(*conds))).scalar_one()
    rows = (
        await db.execute(
            select(Product)
            .options(selectinload(Product.skus))
            .where(*conds)
            .order_by(Product.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars()
    return list(rows), total


async def get_product(db: AsyncSession, product_id: int) -> ProductOut:
    row = (
        await db.execute(
            select(Product).options(selectinload(Product.skus)).where(Product.id == product_id)
        )
    ).scalar_one_or_none()
    if row is None:
        raise BizError("商品不存在", 404)
    return to_product(row)


async def _get_product_row(db: AsyncSession, product_id: int) -> Product:
    row = (await db.execute(select(Product).where(Product.id == product_id))).scalar_one_or_none()
    if row is None:
        raise BizError("商品不存在", 404)
    return row


async def _check_category(db: AsyncSession, category_id: int) -> None:
    if (await db.execute(select(Category.id).where(Category.id == category_id))).first() is None:
        raise BizError("分类不存在")


async def _check_product_code(db: AsyncSession, code: str, self_id: int | None) -> None:
    q = select(Product.id).where(Product.code == code)
    if self_id is not None:
        q = q.where(Product.id != self_id)
    if (await db.execute(q)).first():
        raise BizError("商品编码已存在")


async def _check_sku_codes(db: AsyncSession, codes: list[str], allowed_ids: set[int]) -> None:
    if len(set(codes)) != len(codes):
        raise BizError("规格编码重复")
    if not codes:
        return
    rows = (await db.execute(select(Sku.id, Sku.code).where(Sku.code.in_(codes)))).all()
    for sku_id, _code in rows:
        if sku_id not in allowed_ids:
            raise BizError("规格编码已存在")


# 单据明细对规格的引用；只要存在一条单据（含草稿）就不能删规格，否则会触发 FK RESTRICT
_SKU_REFERENCE_MODELS = (
    PurchaseOrderItem,
    PurchaseReturnItem,
    SalesOrderItem,
    SalesReturnItem,
    StockCheckItem,
)


async def _sku_in_use(db: AsyncSession, sku_id: int) -> bool:
    stock = (
        await db.execute(select(Stock.id).where(Stock.sku_id == sku_id, Stock.qty != 0).limit(1))
    ).first()
    if stock is not None:
        return True
    log = (await db.execute(select(StockLog.id).where(StockLog.sku_id == sku_id).limit(1))).first()
    if log is not None:
        return True
    for model in _SKU_REFERENCE_MODELS:
        ref = (await db.execute(select(model.id).where(model.sku_id == sku_id).limit(1))).first()
        if ref is not None:
            return True
    return False


async def create_product(db: AsyncSession, data: ProductIn) -> ProductOut:
    await _check_category(db, data.category_id)
    await _check_product_code(db, data.code, None)
    await _check_sku_codes(db, [sku.code for sku in data.skus], set())

    row = Product(**_product_fields(data))
    db.add(row)
    await db.flush()
    for sku_in in data.skus:
        db.add(Sku(product_id=row.id, **_sku_fields(sku_in)))
    await db.commit()
    return await get_product(db, row.id)


async def update_product(db: AsyncSession, product_id: int, data: ProductIn) -> ProductOut:
    row = await _get_product_row(db, product_id)
    await _check_category(db, data.category_id)
    await _check_product_code(db, data.code, product_id)

    existing = list(
        (await db.execute(select(Sku).where(Sku.product_id == product_id))).scalars()
    )
    by_id = {sku.id: sku for sku in existing}
    submitted_ids = [sku.id for sku in data.skus if sku.id is not None]
    for sku_id in submitted_ids:
        if sku_id not in by_id:
            raise BizError("规格不属于该商品")

    removed = [sku for sku in existing if sku.id not in set(submitted_ids)]
    for sku in removed:
        if await _sku_in_use(db, sku.id):
            raise BizError("该规格已有库存、流水或单据引用，请改为停用")
    for sku in removed:
        # 现存量为 0 的空库存行随规格一起删掉，避免 FK RESTRICT 拦截
        await db.execute(delete(Stock).where(Stock.sku_id == sku.id))
        await db.delete(sku)
    await db.flush()

    await _check_sku_codes(db, [sku.code for sku in data.skus], set(submitted_ids))
    for sku_in in data.skus:
        values = _sku_fields(sku_in)
        if sku_in.id is None:
            db.add(Sku(product_id=product_id, **values))
        else:
            for k, v in values.items():
                setattr(by_id[sku_in.id], k, v)
    for k, v in _product_fields(data).items():
        setattr(row, k, v)
    await db.commit()
    return await get_product(db, product_id)


async def update_product_status(db: AsyncSession, product_id: int, status: int) -> ProductOut:
    row = await _get_product_row(db, product_id)
    row.status = status
    await db.commit()
    return await get_product(db, product_id)


async def search_skus(db: AsyncSession, *, keyword: str | None, limit: int = 30) -> list[SkuSearchOut]:
    conds = [Sku.status == 1, Product.status == 1]
    if keyword and keyword.strip():
        kw = keyword.strip()
        conds.append(
            or_(
                Sku.code.contains(kw, autoescape=True),
                Product.name.contains(kw, autoescape=True),
                Sku.spec.contains(kw, autoescape=True),
            )
        )
    rows = (
        await db.execute(
            select(
                Sku.id,
                Product.name.label("product_name"),
                Sku.code,
                Sku.spec,
                Sku.retail_price,
                Sku.purchase_unit,
                Sku.purchase_ratio,
                Product.unit,
            )
            .join(Product, Product.id == Sku.product_id)
            .where(*conds)
            .order_by(Sku.id)
            .limit(limit)
        )
    ).all()
    return [
        SkuSearchOut(
            id=row.id,
            product_name=row.product_name,
            code=row.code,
            spec=row.spec,
            retail_price=float(row.retail_price),
            purchase_unit=row.purchase_unit,
            purchase_ratio=float(row.purchase_ratio),
            unit=row.unit,
        )
        for row in rows
    ]
