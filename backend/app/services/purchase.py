"""采购单与采购退货：建单快照、审核入库、退货额度校验。

审核只 commit 一次：状态抢占（`UPDATE ... WHERE status=0`）→ 逐行 `adjust_stock` → 回写
状态/审核人/时间。中途任何异常都会随会话关闭回滚，库存、流水与单据状态同生共死。
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import BizError
from app.models import (
    Product,
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseReturn,
    PurchaseReturnItem,
    Sku,
    Supplier,
)
from app.schemas.purchase import (
    PurchaseOrderIn,
    PurchaseOrderItemOut,
    PurchaseOrderOut,
    PurchaseReturnIn,
    PurchaseReturnItemOut,
    PurchaseReturnOut,
    ReturnableItemOut,
)
from app.services.seq import next_no
from app.services.stock import adjust_stock, default_warehouse_id

ORDER_BIZ_TYPE = "采购入库"
RETURN_BIZ_TYPE = "采购退货"


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _item_out(row: PurchaseOrderItem) -> PurchaseOrderItemOut:
    return PurchaseOrderItemOut(
        id=row.id,
        sku_id=row.sku_id,
        sku_name=row.sku_name,
        spec=row.spec,
        qty=float(row.qty),
        unit=row.unit,
        ratio=float(row.ratio),
        base_qty=float(row.base_qty),
        unit_price=float(row.unit_price),
        amount=float(row.amount),
        returned_base_qty=float(row.returned_base_qty),
    )


def to_order(row: PurchaseOrder, supplier_name: str) -> PurchaseOrderOut:
    return PurchaseOrderOut(
        id=row.id,
        order_no=row.order_no,
        supplier_id=row.supplier_id,
        supplier_name=supplier_name,
        warehouse_id=row.warehouse_id,
        order_date=row.order_date,
        status=row.status,
        total_amount=float(row.total_amount),
        remark=row.remark,
        created_by=row.created_by,
        created_at=row.created_at,
        audited_at=row.audited_at,
        audited_by=row.audited_by,
        items=[_item_out(item) for item in sorted(row.items, key=lambda i: i.id)],
    )


def _return_item_out(row: PurchaseReturnItem) -> PurchaseReturnItemOut:
    return PurchaseReturnItemOut(
        id=row.id,
        purchase_order_item_id=row.purchase_order_item_id,
        sku_id=row.sku_id,
        sku_name=row.sku_name,
        spec=row.spec,
        qty=float(row.qty),
        unit=row.unit,
        ratio=float(row.ratio),
        base_qty=float(row.base_qty),
        unit_price=float(row.unit_price),
        amount=float(row.amount),
    )


def to_return(row: PurchaseReturn, supplier_name: str, order_no: str) -> PurchaseReturnOut:
    return PurchaseReturnOut(
        id=row.id,
        return_no=row.return_no,
        purchase_order_id=row.purchase_order_id,
        purchase_order_no=order_no,
        supplier_id=row.supplier_id,
        supplier_name=supplier_name,
        warehouse_id=row.warehouse_id,
        return_date=row.return_date,
        status=row.status,
        total_amount=float(row.total_amount),
        remark=row.remark,
        created_by=row.created_by,
        created_at=row.created_at,
        audited_at=row.audited_at,
        audited_by=row.audited_by,
        items=[_return_item_out(item) for item in sorted(row.items, key=lambda i: i.id)],
    )


def _order_stmt():
    # populate_existing：让审核/编辑后重新读取时刷新同一会话里的旧对象
    return (
        select(PurchaseOrder, Supplier.name)
        .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
        .options(selectinload(PurchaseOrder.items))
        .execution_options(populate_existing=True)
    )


def _return_stmt():
    return (
        select(PurchaseReturn, Supplier.name, PurchaseOrder.order_no)
        .join(Supplier, Supplier.id == PurchaseReturn.supplier_id)
        .join(PurchaseOrder, PurchaseOrder.id == PurchaseReturn.purchase_order_id)
        .options(selectinload(PurchaseReturn.items))
        .execution_options(populate_existing=True)
    )


async def _check_supplier(db: AsyncSession, supplier_id: int) -> None:
    if (await db.execute(select(Supplier.id).where(Supplier.id == supplier_id))).first() is None:
        raise BizError("供应商不存在")


async def _sku_snapshots(
    db: AsyncSession, sku_ids: list[int]
) -> dict[int, tuple[str, str, str, Decimal]]:
    """按 SKU 取名称/规格/采购单位/换算率快照，缺失的规格直接拒绝。"""
    rows = (
        await db.execute(
            select(
                Sku.id,
                Product.name,
                Sku.spec,
                Sku.purchase_unit,
                Sku.purchase_ratio,
                Product.unit,
            )
            .join(Product, Product.id == Sku.product_id)
            .where(Sku.id.in_(set(sku_ids)))
        )
    ).all()
    snapshots = {
        row.id: (row.name, row.spec, row.purchase_unit or row.unit, row.purchase_ratio)
        for row in rows
    }
    missing = sorted({sku_id for sku_id in sku_ids if sku_id not in snapshots})
    if missing:
        raise BizError(f"规格不存在：{', '.join(str(sku_id) for sku_id in missing)}")
    return snapshots


def _build_order_items(
    data: PurchaseOrderIn, snapshots: dict[int, tuple[str, str, str, Decimal]]
) -> tuple[list[dict], Decimal]:
    rows: list[dict] = []
    total = Decimal("0")
    for line in data.items:
        sku_name, spec, unit, ratio = snapshots[line.sku_id]
        amount = round(line.qty * line.unit_price, 2)
        total += amount
        rows.append(
            {
                "sku_id": line.sku_id,
                "sku_name": sku_name,
                "spec": spec,
                "qty": line.qty,
                "unit": unit,
                "ratio": ratio,
                "base_qty": line.qty * ratio,
                "unit_price": line.unit_price,
                "amount": amount,
            }
        )
    return rows, total


async def create_order(db: AsyncSession, data: PurchaseOrderIn, created_by: int) -> PurchaseOrderOut:
    await _check_supplier(db, data.supplier_id)
    warehouse_id = await default_warehouse_id(db)
    snapshots = await _sku_snapshots(db, [line.sku_id for line in data.items])
    item_rows, total = _build_order_items(data, snapshots)

    last_error: IntegrityError | None = None
    for _ in range(2):
        order = PurchaseOrder(
            order_no=await next_no(db, "CG", PurchaseOrder.order_no),
            supplier_id=data.supplier_id,
            warehouse_id=warehouse_id,
            order_date=data.order_date,
            status=0,
            total_amount=total,
            remark=data.remark,
            created_by=created_by,
        )
        db.add(order)
        for values in item_rows:
            db.add(PurchaseOrderItem(order=order, **values))
        try:
            await db.commit()
        except IntegrityError as exc:
            # 单号撞号（并发）时重取一次号；next_no 的预占保证第二次不会再撞同一个号
            last_error = exc
            await db.rollback()
            continue
        return await get_order(db, order.id)
    raise BizError("单号冲突，请重试") from last_error


async def get_order(db: AsyncSession, order_id: int) -> PurchaseOrderOut:
    row = (await db.execute(_order_stmt().where(PurchaseOrder.id == order_id))).first()
    if row is None:
        raise BizError("采购单不存在", 404)
    return to_order(*row)


async def _get_order_row(db: AsyncSession, order_id: int) -> PurchaseOrder:
    # 锁定读（当前读）：绕过 REPEATABLE READ 快照，读到抢占后已提交的最新表头
    row = (
        await db.execute(
            select(PurchaseOrder)
            .where(PurchaseOrder.id == order_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise BizError("采购单不存在", 404)
    return row


async def _claim_draft_update(
    db: AsyncSession,
    model: type[PurchaseOrder] | type[PurchaseReturn],
    row_id: int,
    values: dict[str, object],
    *,
    missing: str,
    audited: str,
) -> None:
    """条件 UPDATE 抢占草稿行，与审核的 `status=0` 抢占在同一把行锁上串行。

    MySQL 只把「值真的变了」的行计入 affected rows，所以 0 行时持锁复读一次，
    区分「已审核」（400）与「这次提交与原值完全一致」（放行）。
    """
    claimed = await db.execute(
        update(model).where(model.id == row_id, model.status == 0).values(**values)
    )
    if claimed.rowcount:
        return
    status = (
        await db.execute(select(model.status).where(model.id == row_id).with_for_update())
    ).scalar_one_or_none()
    if status is None:
        raise BizError(missing, 404)
    if status != 0:
        raise BizError(audited)


async def _delete_draft(
    db: AsyncSession,
    model: type[PurchaseOrder] | type[PurchaseReturn],
    row_id: int,
    *,
    missing: str,
    audited: str,
) -> None:
    """`DELETE ... WHERE id=? AND status=0`：等待行锁后重新判定，已审核的单据删不掉。"""
    if (await db.execute(select(model.id).where(model.id == row_id))).first() is None:
        raise BizError(missing, 404)
    removed = await db.execute(delete(model).where(model.id == row_id, model.status == 0))
    if removed.rowcount:
        return
    if (await db.execute(select(model.id).where(model.id == row_id))).first() is None:
        raise BizError(missing, 404)
    raise BizError(audited)


async def list_orders(
    db: AsyncSession,
    *,
    keyword: str | None,
    supplier_id: int | None,
    status: int | None,
    start_date: date | None,
    end_date: date | None,
    offset: int,
    limit: int,
) -> tuple[list[PurchaseOrderOut], int]:
    conds = []
    if keyword:
        conds.append(
            or_(
                PurchaseOrder.order_no.contains(keyword, autoescape=True),
                Supplier.name.contains(keyword, autoescape=True),
            )
        )
    if supplier_id is not None:
        conds.append(PurchaseOrder.supplier_id == supplier_id)
    if status is not None:
        conds.append(PurchaseOrder.status == status)
    if start_date is not None:
        conds.append(PurchaseOrder.order_date >= start_date)
    if end_date is not None:
        conds.append(PurchaseOrder.order_date <= end_date)

    total = (
        await db.execute(
            select(func.count())
            .select_from(PurchaseOrder)
            .join(Supplier, Supplier.id == PurchaseOrder.supplier_id)
            .where(*conds)
        )
    ).scalar_one()
    rows = (
        await db.execute(
            _order_stmt()
            .where(*conds)
            .order_by(PurchaseOrder.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [to_order(*row) for row in rows], total


async def update_order(
    db: AsyncSession, order_id: int, data: PurchaseOrderIn
) -> PurchaseOrderOut:
    await _check_supplier(db, data.supplier_id)
    snapshots = await _sku_snapshots(db, [line.sku_id for line in data.items])
    item_rows, total = _build_order_items(data, snapshots)

    await _claim_draft_update(
        db,
        PurchaseOrder,
        order_id,
        {
            "supplier_id": data.supplier_id,
            "order_date": data.order_date,
            "remark": data.remark,
            "total_amount": total,
        },
        missing="采购单不存在",
        audited="单据已审核，不可修改",
    )
    await db.execute(delete(PurchaseOrderItem).where(PurchaseOrderItem.order_id == order_id))
    for values in item_rows:
        db.add(PurchaseOrderItem(order_id=order_id, **values))
    await db.commit()
    return await get_order(db, order_id)


async def delete_order(db: AsyncSession, order_id: int) -> None:
    await _delete_draft(
        db,
        PurchaseOrder,
        order_id,
        missing="采购单不存在",
        audited="单据已审核，不可删除",
    )
    await db.commit()


async def audit_order(db: AsyncSession, order_id: int, audited_by: int) -> PurchaseOrderOut:
    grabbed = await db.execute(
        update(PurchaseOrder)
        .where(PurchaseOrder.id == order_id, PurchaseOrder.status == 0)
        .values(status=1, audited_at=_utc_now(), audited_by=audited_by)
    )
    if grabbed.rowcount == 0:
        if (
            await db.execute(select(PurchaseOrder.id).where(PurchaseOrder.id == order_id))
        ).first() is None:
            raise BizError("采购单不存在", 404)
        raise BizError("单据已处理")

    # 抢占成功后才读明细，且用锁定读（当前读）：并发编辑已被行锁挡在抢占之后，
    # 普通 SELECT 仍会读到请求开始时建立的 RR 快照里的旧明细
    order = await _get_order_row(db, order_id)
    items = list(
        (
            await db.execute(
                select(PurchaseOrderItem)
                .where(PurchaseOrderItem.order_id == order_id)
                .order_by(PurchaseOrderItem.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    for item in items:
        await adjust_stock(
            db,
            warehouse_id=order.warehouse_id,
            sku_id=item.sku_id,
            change_qty=item.base_qty,
            biz_type=ORDER_BIZ_TYPE,
            biz_no=order.order_no,
            biz_date=order.order_date,
            amount=item.amount,
            created_by=audited_by,
        )
    await db.commit()
    return await get_order(db, order_id)


async def list_returnable(db: AsyncSession, order_id: int) -> list[ReturnableItemOut]:
    order = await _audited_order(db, order_id)
    return [
        ReturnableItemOut(
            purchase_order_item_id=item.id,
            sku_id=item.sku_id,
            sku_name=item.sku_name,
            spec=item.spec,
            unit=item.unit,
            ratio=float(item.ratio),
            unit_price=float(item.unit_price),
            ordered_base_qty=float(item.base_qty),
            returned_base_qty=float(item.returned_base_qty),
            remaining_base_qty=float(item.base_qty - item.returned_base_qty),
        )
        for item in sorted(order.items, key=lambda i: i.id)
    ]


async def _get_return_row(db: AsyncSession, return_id: int) -> PurchaseReturn:
    # 锁定读（当前读）：同上，避开 RR 快照里的旧表头
    row = (
        await db.execute(
            select(PurchaseReturn)
            .where(PurchaseReturn.id == return_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise BizError("采购退货单不存在", 404)
    return row


async def _audited_order(db: AsyncSession, order_id: int) -> PurchaseOrder:
    order = (
        await db.execute(
            select(PurchaseOrder)
            .options(selectinload(PurchaseOrder.items))
            .where(PurchaseOrder.id == order_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if order is None:
        raise BizError("采购单不存在", 404)
    if order.status != 1:
        raise BizError("原采购单未审核，不能退货")
    return order


def _build_return_items(
    data: PurchaseReturnIn, order_items: dict[int, PurchaseOrderItem]
) -> tuple[list[dict], Decimal]:
    requested: dict[int, Decimal] = {}
    rows: list[dict] = []
    total = Decimal("0")
    for line in data.items:
        original = order_items.get(line.purchase_order_item_id)
        if original is None:
            raise BizError(f"退货明细不属于该采购单：{line.purchase_order_item_id}")
        base_qty = line.qty * original.ratio
        requested[original.id] = requested.get(original.id, Decimal("0")) + base_qty
        remaining = original.base_qty - original.returned_base_qty
        if requested[original.id] > remaining:
            raise BizError(
                f"退货数量超过可退数量：{original.sku_name} {original.spec} 可退 {remaining}"
            )
        unit_price = original.unit_price if line.unit_price is None else line.unit_price
        amount = round(line.qty * unit_price, 2)
        total += amount
        rows.append(
            {
                "purchase_order_item_id": original.id,
                "sku_id": original.sku_id,
                "sku_name": original.sku_name,
                "spec": original.spec,
                "qty": line.qty,
                "unit": original.unit,
                "ratio": original.ratio,
                "base_qty": base_qty,
                "unit_price": unit_price,
                "amount": amount,
            }
        )
    return rows, total


async def create_return(
    db: AsyncSession, data: PurchaseReturnIn, created_by: int
) -> PurchaseReturnOut:
    order = await _audited_order(db, data.purchase_order_id)
    item_rows, total = _build_return_items(data, {item.id: item for item in order.items})

    last_error: IntegrityError | None = None
    for _ in range(2):
        row = PurchaseReturn(
            return_no=await next_no(db, "CT", PurchaseReturn.return_no),
            purchase_order_id=order.id,
            supplier_id=order.supplier_id,
            warehouse_id=order.warehouse_id,
            return_date=data.return_date,
            status=0,
            total_amount=total,
            remark=data.remark,
            created_by=created_by,
        )
        db.add(row)
        for values in item_rows:
            db.add(PurchaseReturnItem(return_=row, **values))
        try:
            await db.commit()
        except IntegrityError as exc:
            last_error = exc
            await db.rollback()
            continue
        return await get_return(db, row.id)
    raise BizError("单号冲突，请重试") from last_error


async def get_return(db: AsyncSession, return_id: int) -> PurchaseReturnOut:
    row = (await db.execute(_return_stmt().where(PurchaseReturn.id == return_id))).first()
    if row is None:
        raise BizError("采购退货单不存在", 404)
    return to_return(*row)


async def list_returns(
    db: AsyncSession,
    *,
    keyword: str | None,
    supplier_id: int | None,
    status: int | None,
    start_date: date | None,
    end_date: date | None,
    offset: int,
    limit: int,
) -> tuple[list[PurchaseReturnOut], int]:
    conds = []
    if keyword:
        conds.append(
            or_(
                PurchaseReturn.return_no.contains(keyword, autoescape=True),
                Supplier.name.contains(keyword, autoescape=True),
            )
        )
    if supplier_id is not None:
        conds.append(PurchaseReturn.supplier_id == supplier_id)
    if status is not None:
        conds.append(PurchaseReturn.status == status)
    if start_date is not None:
        conds.append(PurchaseReturn.return_date >= start_date)
    if end_date is not None:
        conds.append(PurchaseReturn.return_date <= end_date)

    total = (
        await db.execute(
            select(func.count())
            .select_from(PurchaseReturn)
            .join(Supplier, Supplier.id == PurchaseReturn.supplier_id)
            .where(*conds)
        )
    ).scalar_one()
    rows = (
        await db.execute(
            _return_stmt()
            .where(*conds)
            .order_by(PurchaseReturn.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [to_return(*row) for row in rows], total


async def update_return(
    db: AsyncSession, return_id: int, data: PurchaseReturnIn
) -> PurchaseReturnOut:
    order = await _audited_order(db, data.purchase_order_id)
    item_rows, total = _build_return_items(data, {item.id: item for item in order.items})

    await _claim_draft_update(
        db,
        PurchaseReturn,
        return_id,
        {
            "purchase_order_id": order.id,
            "supplier_id": order.supplier_id,
            "warehouse_id": order.warehouse_id,
            "return_date": data.return_date,
            "remark": data.remark,
            "total_amount": total,
        },
        missing="采购退货单不存在",
        audited="单据已审核，不可修改",
    )
    await db.execute(delete(PurchaseReturnItem).where(PurchaseReturnItem.return_id == return_id))
    for values in item_rows:
        db.add(PurchaseReturnItem(return_id=return_id, **values))
    await db.commit()
    return await get_return(db, return_id)


async def delete_return(db: AsyncSession, return_id: int) -> None:
    await _delete_draft(
        db,
        PurchaseReturn,
        return_id,
        missing="采购退货单不存在",
        audited="单据已审核，不可删除",
    )
    await db.commit()


async def audit_return(db: AsyncSession, return_id: int, audited_by: int) -> PurchaseReturnOut:
    grabbed = await db.execute(
        update(PurchaseReturn)
        .where(PurchaseReturn.id == return_id, PurchaseReturn.status == 0)
        .values(status=1, audited_at=_utc_now(), audited_by=audited_by)
    )
    if grabbed.rowcount == 0:
        if (
            await db.execute(select(PurchaseReturn.id).where(PurchaseReturn.id == return_id))
        ).first() is None:
            raise BizError("采购退货单不存在", 404)
        raise BizError("单据已处理")

    # 抢占成功后才读明细，且用锁定读（当前读），避免按 RR 快照里的旧明细累加/扣库存
    row = await _get_return_row(db, return_id)
    items = list(
        (
            await db.execute(
                select(PurchaseReturnItem)
                .where(PurchaseReturnItem.return_id == return_id)
                .order_by(PurchaseReturnItem.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )

    # 同一原明细行可能拆成多行，按原行汇总后再校验额度并累加
    totals: dict[int, Decimal] = {}
    for item in items:
        totals[item.purchase_order_item_id] = (
            totals.get(item.purchase_order_item_id, Decimal("0")) + item.base_qty
        )

    originals: dict[int, PurchaseOrderItem] = {}
    for item_id, base_qty in totals.items():
        original = (
            await db.execute(
                select(PurchaseOrderItem)
                .where(PurchaseOrderItem.id == item_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if original is None:
            raise BizError("原采购明细不存在")
        remaining = original.base_qty - original.returned_base_qty
        if base_qty > remaining:
            raise BizError(
                f"退货数量超过可退数量：{original.sku_name} {original.spec} 可退 {remaining}"
            )
        originals[item_id] = original

    for item_id, base_qty in totals.items():
        originals[item_id].returned_base_qty = originals[item_id].returned_base_qty + base_qty

    for item in items:
        await adjust_stock(
            db,
            warehouse_id=row.warehouse_id,
            sku_id=item.sku_id,
            change_qty=-item.base_qty,
            biz_type=RETURN_BIZ_TYPE,
            biz_no=row.return_no,
            biz_date=row.return_date,
            amount=item.amount,
            created_by=audited_by,
        )
    await db.commit()
    return await get_return(db, return_id)
