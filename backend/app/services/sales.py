"""销售单与销售退货：散客/客户快照、审核出库、退货额度校验。

审核只 commit 一次，且**先条件抢占 `status=0` 再读明细**：编辑请求在行锁上排队，
抢占成功后读到的必然是最终提交的明细，不会按旧明细入账。中途任何异常随事务回滚，
库存、流水与单据状态同生共死。
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import BizError
from app.models import (
    Customer,
    Product,
    SalesOrder,
    SalesOrderItem,
    SalesReturn,
    SalesReturnItem,
    Sku,
)
from app.schemas.sales import (
    ReturnableItemOut,
    SalesOrderIn,
    SalesOrderItemOut,
    SalesOrderOut,
    SalesReturnIn,
    SalesReturnItemOut,
    SalesReturnOut,
)
from app.services.seq import next_no
from app.services.stock import adjust_stock, default_warehouse_id

ORDER_BIZ_TYPE = "销售出库"
RETURN_BIZ_TYPE = "销售退货"


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _item_out(row: SalesOrderItem) -> SalesOrderItemOut:
    return SalesOrderItemOut(
        id=row.id,
        sku_id=row.sku_id,
        sku_name=row.sku_name,
        spec=row.spec,
        qty=float(row.qty),
        unit_price=float(row.unit_price),
        amount=float(row.amount),
        returned_qty=float(row.returned_qty),
    )


def to_order(row: SalesOrder) -> SalesOrderOut:
    return SalesOrderOut(
        id=row.id,
        order_no=row.order_no,
        customer_id=row.customer_id,
        customer_name=row.customer_name,
        warehouse_id=row.warehouse_id,
        sales_date=row.sales_date,
        status=row.status,
        total_amount=float(row.total_amount),
        discount_amount=float(row.discount_amount),
        payable_amount=float(row.payable_amount),
        paid_amount=float(row.paid_amount),
        pay_method=row.pay_method,
        remark=row.remark,
        created_by=row.created_by,
        created_at=row.created_at,
        audited_at=row.audited_at,
        audited_by=row.audited_by,
        items=[_item_out(item) for item in sorted(row.items, key=lambda i: i.id)],
    )


def _return_item_out(row: SalesReturnItem) -> SalesReturnItemOut:
    return SalesReturnItemOut(
        id=row.id,
        sales_order_item_id=row.sales_order_item_id,
        sku_id=row.sku_id,
        sku_name=row.sku_name,
        spec=row.spec,
        qty=float(row.qty),
        unit_price=float(row.unit_price),
        amount=float(row.amount),
    )


def to_return(row: SalesReturn, order_no: str) -> SalesReturnOut:
    return SalesReturnOut(
        id=row.id,
        return_no=row.return_no,
        sales_order_id=row.sales_order_id,
        sales_order_no=order_no,
        customer_id=row.customer_id,
        customer_name=row.customer_name,
        warehouse_id=row.warehouse_id,
        return_date=row.return_date,
        status=row.status,
        total_amount=float(row.total_amount),
        refund_amount=float(row.refund_amount),
        remark=row.remark,
        created_by=row.created_by,
        created_at=row.created_at,
        audited_at=row.audited_at,
        audited_by=row.audited_by,
        items=[_return_item_out(item) for item in sorted(row.items, key=lambda i: i.id)],
    )


def _order_stmt():
    # populate_existing：审核/编辑后重新读取时刷新同一会话里的旧对象
    return (
        select(SalesOrder)
        .options(selectinload(SalesOrder.items))
        .execution_options(populate_existing=True)
    )


def _return_stmt():
    return (
        select(SalesReturn, SalesOrder.order_no)
        .join(SalesOrder, SalesOrder.id == SalesReturn.sales_order_id)
        .options(selectinload(SalesReturn.items))
        .execution_options(populate_existing=True)
    )


async def _customer_name(db: AsyncSession, data: SalesOrderIn) -> str | None:
    """传了客户就必须存在，且快照以档案名为准；散客保留前端传来的名字（可为空）。"""
    if data.customer_id is None:
        return data.customer_name
    name = (
        await db.execute(select(Customer.name).where(Customer.id == data.customer_id))
    ).scalar_one_or_none()
    if name is None:
        raise BizError("客户不存在")
    return name


async def _sku_snapshots(db: AsyncSession, sku_ids: list[int]) -> dict[int, tuple[str, str]]:
    """销售按基本单位，只需要名称/规格快照；缺失的规格直接拒绝。"""
    rows = (
        await db.execute(
            select(Sku.id, Product.name, Sku.spec)
            .join(Product, Product.id == Sku.product_id)
            .where(Sku.id.in_(set(sku_ids)))
        )
    ).all()
    snapshots = {row.id: (row.name, row.spec) for row in rows}
    missing = sorted({sku_id for sku_id in sku_ids if sku_id not in snapshots})
    if missing:
        raise BizError(f"规格不存在：{', '.join(str(sku_id) for sku_id in missing)}")
    return snapshots


def _build_order_items(
    data: SalesOrderIn, snapshots: dict[int, tuple[str, str]]
) -> tuple[list[dict], Decimal]:
    rows: list[dict] = []
    total = Decimal("0")
    for line in data.items:
        sku_name, spec = snapshots[line.sku_id]
        amount = round(line.qty * line.unit_price, 2)
        total += amount
        rows.append(
            {
                "sku_id": line.sku_id,
                "sku_name": sku_name,
                "spec": spec,
                "qty": line.qty,
                "unit_price": line.unit_price,
                "amount": amount,
            }
        )
    return rows, total


def _resolve_amounts(data: SalesOrderIn, total: Decimal) -> tuple[Decimal, Decimal, Decimal]:
    """折扣、应付、实收：折扣不能超过合计，任何金额为负都拒绝。"""
    discount = data.discount_amount
    if discount < 0:
        raise BizError("折扣不能为负")
    if discount > total:
        raise BizError("折扣不能超过合计")
    payable = total - discount
    paid = payable if data.paid_amount is None else data.paid_amount
    if paid < 0:
        raise BizError("实收不能为负")
    return discount, payable, paid


def _resolve_refund(data: SalesReturnIn, total: Decimal) -> Decimal:
    refund = total if data.refund_amount is None else data.refund_amount
    if refund < 0:
        raise BizError("退款金额不能为负")
    return refund


async def create_order(db: AsyncSession, data: SalesOrderIn, created_by: int) -> SalesOrderOut:
    customer_name = await _customer_name(db, data)
    warehouse_id = await default_warehouse_id(db)
    snapshots = await _sku_snapshots(db, [line.sku_id for line in data.items])
    item_rows, total = _build_order_items(data, snapshots)
    discount, payable, paid = _resolve_amounts(data, total)

    last_error: IntegrityError | None = None
    for _ in range(2):
        order = SalesOrder(
            order_no=await next_no(db, "XS", SalesOrder.order_no),
            customer_id=data.customer_id,
            customer_name=customer_name,
            warehouse_id=warehouse_id,
            sales_date=data.sales_date,
            status=0,
            total_amount=total,
            discount_amount=discount,
            payable_amount=payable,
            paid_amount=paid,
            pay_method=data.pay_method,
            remark=data.remark,
            created_by=created_by,
        )
        db.add(order)
        for values in item_rows:
            db.add(SalesOrderItem(order=order, **values))
        try:
            await db.commit()
        except IntegrityError as exc:
            # 单号撞号（并发）时重取一次号；next_no 的预占保证第二次不会再撞同一个号
            last_error = exc
            await db.rollback()
            continue
        return await get_order(db, order.id)
    raise BizError("单号冲突，请重试") from last_error


async def get_order(db: AsyncSession, order_id: int) -> SalesOrderOut:
    row = (await db.execute(_order_stmt().where(SalesOrder.id == order_id))).scalar_one_or_none()
    if row is None:
        raise BizError("销售单不存在", 404)
    return to_order(row)


async def _get_order_row(db: AsyncSession, order_id: int) -> SalesOrder:
    # 锁定读（当前读）：绕过 REPEATABLE READ 快照，读到抢占后已提交的最新表头
    row = (
        await db.execute(
            select(SalesOrder)
            .where(SalesOrder.id == order_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise BizError("销售单不存在", 404)
    return row


async def _claim_draft_update(
    db: AsyncSession,
    model: type[SalesOrder] | type[SalesReturn],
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
    model: type[SalesOrder] | type[SalesReturn],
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
    customer_id: int | None,
    status: int | None,
    start_date: date | None,
    end_date: date | None,
    offset: int,
    limit: int,
) -> tuple[list[SalesOrderOut], int]:
    conds = []
    if keyword:
        conds.append(
            or_(
                SalesOrder.order_no.contains(keyword, autoescape=True),
                SalesOrder.customer_name.contains(keyword, autoescape=True),
            )
        )
    if customer_id is not None:
        conds.append(SalesOrder.customer_id == customer_id)
    if status is not None:
        conds.append(SalesOrder.status == status)
    if start_date is not None:
        conds.append(SalesOrder.sales_date >= start_date)
    if end_date is not None:
        conds.append(SalesOrder.sales_date <= end_date)

    total = (
        await db.execute(select(func.count()).select_from(SalesOrder).where(*conds))
    ).scalar_one()
    rows = (
        await db.execute(
            _order_stmt()
            .where(*conds)
            .order_by(SalesOrder.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).scalars()
    return [to_order(row) for row in rows], total


async def update_order(db: AsyncSession, order_id: int, data: SalesOrderIn) -> SalesOrderOut:
    customer_name = await _customer_name(db, data)
    snapshots = await _sku_snapshots(db, [line.sku_id for line in data.items])
    item_rows, total = _build_order_items(data, snapshots)
    discount, payable, paid = _resolve_amounts(data, total)

    await _claim_draft_update(
        db,
        SalesOrder,
        order_id,
        {
            "customer_id": data.customer_id,
            "customer_name": customer_name,
            "sales_date": data.sales_date,
            "total_amount": total,
            "discount_amount": discount,
            "payable_amount": payable,
            "paid_amount": paid,
            "pay_method": data.pay_method,
            "remark": data.remark,
        },
        missing="销售单不存在",
        audited="单据已审核，不可修改",
    )
    await db.execute(delete(SalesOrderItem).where(SalesOrderItem.order_id == order_id))
    for values in item_rows:
        db.add(SalesOrderItem(order_id=order_id, **values))
    await db.commit()
    return await get_order(db, order_id)


async def delete_order(db: AsyncSession, order_id: int) -> None:
    await _delete_draft(
        db,
        SalesOrder,
        order_id,
        missing="销售单不存在",
        audited="单据已审核，不可删除",
    )
    await db.commit()


async def audit_order(db: AsyncSession, order_id: int, audited_by: int) -> SalesOrderOut:
    grabbed = await db.execute(
        update(SalesOrder)
        .where(SalesOrder.id == order_id, SalesOrder.status == 0)
        .values(status=1, audited_at=_utc_now(), audited_by=audited_by)
    )
    if grabbed.rowcount == 0:
        if (
            await db.execute(select(SalesOrder.id).where(SalesOrder.id == order_id))
        ).first() is None:
            raise BizError("销售单不存在", 404)
        raise BizError("单据已处理")

    # 抢占成功后才读明细，且用锁定读（当前读）：并发编辑已被行锁挡在抢占之后，
    # 普通 SELECT 仍会读到请求开始时建立的 RR 快照里的旧明细
    order = await _get_order_row(db, order_id)
    items = list(
        (
            await db.execute(
                select(SalesOrderItem)
                .where(SalesOrderItem.order_id == order_id)
                .order_by(SalesOrderItem.id)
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
            change_qty=-item.qty,
            biz_type=ORDER_BIZ_TYPE,
            biz_no=order.order_no,
            biz_date=order.sales_date,
            amount=item.amount,
            created_by=audited_by,
        )
    await db.commit()
    return await get_order(db, order_id)


async def list_returnable(db: AsyncSession, order_id: int) -> list[ReturnableItemOut]:
    order = await _audited_order(db, order_id)
    return [
        ReturnableItemOut(
            sales_order_item_id=item.id,
            sku_id=item.sku_id,
            sku_name=item.sku_name,
            spec=item.spec,
            unit_price=float(item.unit_price),
            ordered_qty=float(item.qty),
            returned_qty=float(item.returned_qty),
            remaining_qty=float(item.qty - item.returned_qty),
        )
        for item in sorted(order.items, key=lambda i: i.id)
    ]


async def _get_return_row(db: AsyncSession, return_id: int) -> SalesReturn:
    # 锁定读（当前读）：同上，避开 RR 快照里的旧表头
    row = (
        await db.execute(
            select(SalesReturn)
            .where(SalesReturn.id == return_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise BizError("销售退货单不存在", 404)
    return row


async def _audited_order(db: AsyncSession, order_id: int) -> SalesOrder:
    order = (await db.execute(_order_stmt().where(SalesOrder.id == order_id))).scalar_one_or_none()
    if order is None:
        raise BizError("销售单不存在", 404)
    if order.status != 1:
        raise BizError("原销售单未审核，不能退货")
    return order


def _build_return_items(
    data: SalesReturnIn, order_items: dict[int, SalesOrderItem]
) -> tuple[list[dict], Decimal]:
    requested: dict[int, Decimal] = {}
    rows: list[dict] = []
    total = Decimal("0")
    for line in data.items:
        original = order_items.get(line.sales_order_item_id)
        if original is None:
            raise BizError(f"退货明细不属于该销售单：{line.sales_order_item_id}")
        requested[original.id] = requested.get(original.id, Decimal("0")) + line.qty
        remaining = original.qty - original.returned_qty
        if requested[original.id] > remaining:
            raise BizError(
                f"退货数量超过可退数量：{original.sku_name} {original.spec} 可退 {remaining}"
            )
        unit_price = original.unit_price if line.unit_price is None else line.unit_price
        amount = round(line.qty * unit_price, 2)
        total += amount
        rows.append(
            {
                "sales_order_item_id": original.id,
                "sku_id": original.sku_id,
                "sku_name": original.sku_name,
                "spec": original.spec,
                "qty": line.qty,
                "unit_price": unit_price,
                "amount": amount,
            }
        )
    return rows, total


async def create_return(
    db: AsyncSession, data: SalesReturnIn, created_by: int
) -> SalesReturnOut:
    order = await _audited_order(db, data.sales_order_id)
    item_rows, total = _build_return_items(data, {item.id: item for item in order.items})
    refund = _resolve_refund(data, total)

    last_error: IntegrityError | None = None
    for _ in range(2):
        row = SalesReturn(
            return_no=await next_no(db, "XT", SalesReturn.return_no),
            sales_order_id=order.id,
            customer_id=order.customer_id,
            customer_name=order.customer_name,
            warehouse_id=order.warehouse_id,
            return_date=data.return_date,
            status=0,
            total_amount=total,
            refund_amount=refund,
            remark=data.remark,
            created_by=created_by,
        )
        db.add(row)
        for values in item_rows:
            db.add(SalesReturnItem(return_=row, **values))
        try:
            await db.commit()
        except IntegrityError as exc:
            last_error = exc
            await db.rollback()
            continue
        return await get_return(db, row.id)
    raise BizError("单号冲突，请重试") from last_error


async def get_return(db: AsyncSession, return_id: int) -> SalesReturnOut:
    row = (await db.execute(_return_stmt().where(SalesReturn.id == return_id))).first()
    if row is None:
        raise BizError("销售退货单不存在", 404)
    return to_return(*row)


async def list_returns(
    db: AsyncSession,
    *,
    keyword: str | None,
    customer_id: int | None,
    status: int | None,
    start_date: date | None,
    end_date: date | None,
    offset: int,
    limit: int,
) -> tuple[list[SalesReturnOut], int]:
    conds = []
    if keyword:
        conds.append(
            or_(
                SalesReturn.return_no.contains(keyword, autoescape=True),
                SalesReturn.customer_name.contains(keyword, autoescape=True),
            )
        )
    if customer_id is not None:
        conds.append(SalesReturn.customer_id == customer_id)
    if status is not None:
        conds.append(SalesReturn.status == status)
    if start_date is not None:
        conds.append(SalesReturn.return_date >= start_date)
    if end_date is not None:
        conds.append(SalesReturn.return_date <= end_date)

    total = (
        await db.execute(select(func.count()).select_from(SalesReturn).where(*conds))
    ).scalar_one()
    rows = (
        await db.execute(
            _return_stmt()
            .where(*conds)
            .order_by(SalesReturn.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [to_return(*row) for row in rows], total


async def update_return(
    db: AsyncSession, return_id: int, data: SalesReturnIn
) -> SalesReturnOut:
    order = await _audited_order(db, data.sales_order_id)
    item_rows, total = _build_return_items(data, {item.id: item for item in order.items})
    refund = _resolve_refund(data, total)

    await _claim_draft_update(
        db,
        SalesReturn,
        return_id,
        {
            "sales_order_id": order.id,
            "customer_id": order.customer_id,
            "customer_name": order.customer_name,
            "warehouse_id": order.warehouse_id,
            "return_date": data.return_date,
            "total_amount": total,
            "refund_amount": refund,
            "remark": data.remark,
        },
        missing="销售退货单不存在",
        audited="单据已审核，不可修改",
    )
    await db.execute(delete(SalesReturnItem).where(SalesReturnItem.return_id == return_id))
    for values in item_rows:
        db.add(SalesReturnItem(return_id=return_id, **values))
    await db.commit()
    return await get_return(db, return_id)


async def delete_return(db: AsyncSession, return_id: int) -> None:
    await _delete_draft(
        db,
        SalesReturn,
        return_id,
        missing="销售退货单不存在",
        audited="单据已审核，不可删除",
    )
    await db.commit()


async def audit_return(db: AsyncSession, return_id: int, audited_by: int) -> SalesReturnOut:
    grabbed = await db.execute(
        update(SalesReturn)
        .where(SalesReturn.id == return_id, SalesReturn.status == 0)
        .values(status=1, audited_at=_utc_now(), audited_by=audited_by)
    )
    if grabbed.rowcount == 0:
        if (
            await db.execute(select(SalesReturn.id).where(SalesReturn.id == return_id))
        ).first() is None:
            raise BizError("销售退货单不存在", 404)
        raise BizError("单据已处理")

    # 抢占成功后才读明细，且用锁定读（当前读），避免按 RR 快照里的旧明细累加/加库存
    row = await _get_return_row(db, return_id)
    items = list(
        (
            await db.execute(
                select(SalesReturnItem)
                .where(SalesReturnItem.return_id == return_id)
                .order_by(SalesReturnItem.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )

    # 同一原明细行可能拆成多行，按原行汇总后再校验额度并累加
    totals: dict[int, Decimal] = {}
    for item in items:
        totals[item.sales_order_item_id] = (
            totals.get(item.sales_order_item_id, Decimal("0")) + item.qty
        )

    originals: dict[int, SalesOrderItem] = {}
    for item_id, qty in totals.items():
        original = (
            await db.execute(
                select(SalesOrderItem)
                .where(SalesOrderItem.id == item_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if original is None:
            raise BizError("原销售明细不存在")
        remaining = original.qty - original.returned_qty
        if qty > remaining:
            raise BizError(
                f"退货数量超过可退数量：{original.sku_name} {original.spec} 可退 {remaining}"
            )
        originals[item_id] = original

    for item_id, qty in totals.items():
        originals[item_id].returned_qty = originals[item_id].returned_qty + qty

    for item in items:
        await adjust_stock(
            db,
            warehouse_id=row.warehouse_id,
            sku_id=item.sku_id,
            change_qty=item.qty,
            biz_type=RETURN_BIZ_TYPE,
            biz_no=row.return_no,
            biz_date=row.return_date,
            amount=item.amount,
            created_by=audited_by,
        )
    await db.commit()
    return await get_return(db, return_id)
