"""进销存与销售报表：全部从流水与单据聚合，不建汇总表。

进销存严格按 `biz_stock_log.biz_date` 归期（不看 `created_at`，补录/倒填日期按业务日期归期）：
期初 = `biz_date < start_date` 的变化量之和；入库 = 采购入库 + 销售退货 + 盘盈 + 期初建账；
出库 = 销售出库 + 采购退货 + 盘亏；期末 = 期初 + 入库 − 出库。
期初建账也是增加库存的流水，计入入库列，这样期末才能与 `biz_stock.qty` 对得上。
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import and_, case, func, literal, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Product, SalesOrder, SalesOrderItem, Sku, StockLog
from app.schemas.report import DaySalesRow, InoutRow, SkuSalesRow

IN_BIZ_TYPES = ("采购入库", "销售退货", "盘盈", "期初建账")
OUT_BIZ_TYPES = ("销售出库", "采购退货", "盘亏")
PURCHASE_BIZ_TYPE = "采购入库"
SALES_BIZ_TYPE = "销售出库"


def _dec(value: object) -> Decimal:
    return Decimal(str(value))


def _sum_case(cond: object, value: object):
    return func.coalesce(func.sum(case((cond, value), else_=0)), 0)


def _period(start_date: date | None, end_date: date | None):
    conds = []
    if start_date is not None:
        conds.append(StockLog.biz_date >= start_date)
    if end_date is not None:
        conds.append(StockLog.biz_date <= end_date)
    return and_(*conds) if conds else true()


async def inout_report(
    db: AsyncSession,
    *,
    start_date: date | None,
    end_date: date | None,
    category_id: int | None,
    keyword: str | None,
) -> list[InoutRow]:
    period = _period(start_date, end_date)
    opening = (
        _sum_case(StockLog.biz_date < start_date, StockLog.change_qty)
        if start_date is not None
        else literal(Decimal("0"))
    )
    in_qty = _sum_case(and_(period, StockLog.biz_type.in_(IN_BIZ_TYPES)), StockLog.change_qty)
    out_qty = _sum_case(and_(period, StockLog.biz_type.in_(OUT_BIZ_TYPES)), -StockLog.change_qty)
    purchase_amount = _sum_case(
        and_(period, StockLog.biz_type == PURCHASE_BIZ_TYPE), func.coalesce(StockLog.amount, 0)
    )
    sales_amount = _sum_case(
        and_(period, StockLog.biz_type == SALES_BIZ_TYPE), func.coalesce(StockLog.amount, 0)
    )
    sale_qty = _sum_case(and_(period, StockLog.biz_type == SALES_BIZ_TYPE), -StockLog.change_qty)

    # 本期单仓业务：写路径只落默认仓；报表按全部仓库流水聚合，
    # 所以期末 = 期初 + 入库 − 出库 等于 Σ biz_stock.qty（全仓现存量之和）。
    agg = (
        select(
            StockLog.sku_id.label("sku_id"),
            opening.label("opening_qty"),
            in_qty.label("in_qty"),
            out_qty.label("out_qty"),
            purchase_amount.label("purchase_amount"),
            sales_amount.label("sales_amount"),
            sale_qty.label("sale_qty"),
        )
        .group_by(StockLog.sku_id)
        # 无期初且本期无进出的规格（例如区间内买卖相抵）不出行，避免整行 0 的噪声
        .having(or_(opening != 0, in_qty != 0, out_qty != 0))
        .subquery()
    )

    conds = []
    if category_id is not None:
        conds.append(Product.category_id == category_id)
    kw = (keyword or "").strip()
    if kw:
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
                agg.c.sku_id,
                Product.name.label("product_name"),
                Sku.code.label("sku_code"),
                Sku.spec.label("spec"),
                Product.unit.label("unit"),
                agg.c.opening_qty,
                agg.c.in_qty,
                agg.c.out_qty,
                agg.c.purchase_amount,
                agg.c.sales_amount,
                agg.c.sale_qty,
                Sku.purchase_price,
            )
            .join(Sku, Sku.id == agg.c.sku_id)
            .join(Product, Product.id == Sku.product_id)
            .where(*conds)
            .order_by(Product.name, Sku.id)
        )
    ).all()
    return [
        InoutRow(
            sku_id=row.sku_id,
            product_name=row.product_name,
            sku_code=row.sku_code,
            spec=row.spec,
            unit=row.unit,
            opening_qty=float(row.opening_qty),
            in_qty=float(row.in_qty),
            out_qty=float(row.out_qty),
            closing_qty=float(_dec(row.opening_qty) + _dec(row.in_qty) - _dec(row.out_qty)),
            purchase_amount=float(row.purchase_amount),
            sales_amount=float(row.sales_amount),
            gross_profit=float(
                round(
                    _dec(row.sales_amount) - _dec(row.sale_qty) * _dec(row.purchase_price), 2
                )
            ),
        )
        for row in rows
    ]


def _order_conds(
    start_date: date | None, end_date: date | None
) -> list[object]:
    # 销售统计不计草稿，只统计已完成单据
    conds: list[object] = [SalesOrder.status == 1]
    if start_date is not None:
        conds.append(SalesOrder.sales_date >= start_date)
    if end_date is not None:
        conds.append(SalesOrder.sales_date <= end_date)
    return conds


async def sales_report(
    db: AsyncSession,
    *,
    start_date: date | None,
    end_date: date | None,
    group_by: str,
) -> list[DaySalesRow] | list[SkuSalesRow]:
    if group_by == "sku":
        return await _sales_by_sku(db, start_date=start_date, end_date=end_date)
    return await _sales_by_day(db, start_date=start_date, end_date=end_date)


async def _sales_by_day(
    db: AsyncSession, *, start_date: date | None, end_date: date | None
) -> list[DaySalesRow]:
    conds = _order_conds(start_date, end_date)
    # 金额与单数按单据头聚合，数量按明细聚合，避免 join 明细后实收被行数放大
    orders = (
        await db.execute(
            select(
                SalesOrder.sales_date.label("sales_date"),
                func.count(SalesOrder.id).label("order_count"),
                func.coalesce(func.sum(SalesOrder.paid_amount), 0).label("amount"),
            )
            .where(*conds)
            .group_by(SalesOrder.sales_date)
            .order_by(SalesOrder.sales_date)
        )
    ).all()
    qty_rows = (
        await db.execute(
            select(
                SalesOrder.sales_date.label("sales_date"),
                func.coalesce(func.sum(SalesOrderItem.qty), 0).label("qty"),
            )
            .join(SalesOrderItem, SalesOrderItem.order_id == SalesOrder.id)
            .where(*conds)
            .group_by(SalesOrder.sales_date)
        )
    ).all()
    qty_by_date = {row.sales_date: row.qty for row in qty_rows}
    return [
        DaySalesRow(
            sales_date=row.sales_date,
            order_count=row.order_count,
            qty=float(qty_by_date.get(row.sales_date, 0)),
            amount=float(row.amount),
        )
        for row in orders
    ]


async def _sales_by_sku(
    db: AsyncSession, *, start_date: date | None, end_date: date | None
) -> list[SkuSalesRow]:
    conds = _order_conds(start_date, end_date)
    rows = (
        await db.execute(
            select(
                SalesOrder.id.label("order_id"),
                SalesOrderItem.sku_id.label("sku_id"),
                SalesOrderItem.qty.label("qty"),
                SalesOrderItem.amount.label("amount"),
                SalesOrder.total_amount.label("total_amount"),
                SalesOrder.paid_amount.label("paid_amount"),
                Product.name.label("product_name"),
                Sku.spec.label("spec"),
                Sku.purchase_price.label("purchase_price"),
            )
            .join(SalesOrder, SalesOrder.id == SalesOrderItem.order_id)
            .join(Sku, Sku.id == SalesOrderItem.sku_id)
            .join(Product, Product.id == Sku.product_id)
            .where(*conds)
            .order_by(SalesOrder.id, SalesOrderItem.id)
        )
    ).all()

    # 整单折扣/抹零只落在单据头上，按规格统计必须把 paid_amount 按行金额占比分摊回明细行，
    # 这样按日（实收）与按规格两张表的金额合计才能对账。尾差补到该单最后一行，
    # 保证每单分摊之和恰好等于 paid_amount；total_amount 为 0 的单据整单分摊 0。
    by_order: dict[int, list] = {}
    for row in rows:
        by_order.setdefault(row.order_id, []).append(row)

    sku_qty: dict[int, Decimal] = {}
    sku_amount: dict[int, Decimal] = {}
    meta: dict[int, tuple[str, str, Decimal]] = {}
    for lines in by_order.values():
        total = _dec(lines[0].total_amount)
        paid = _dec(lines[0].paid_amount)
        shares = [
            round(_dec(line.amount) / total * paid, 2) if total != 0 else Decimal("0")
            for line in lines
        ]
        if total != 0 and shares:
            shares[-1] += paid - sum(shares)
        for line, share in zip(lines, shares, strict=True):
            sku_qty[line.sku_id] = sku_qty.get(line.sku_id, Decimal("0")) + _dec(line.qty)
            sku_amount[line.sku_id] = sku_amount.get(line.sku_id, Decimal("0")) + share
            meta[line.sku_id] = (line.product_name, line.spec, _dec(line.purchase_price))

    return [
        SkuSalesRow(
            sku_id=sku_id,
            product_name=meta[sku_id][0],
            spec=meta[sku_id][1],
            qty=float(qty),
            amount=float(sku_amount[sku_id]),
            gross_profit=float(round(sku_amount[sku_id] - qty * meta[sku_id][2], 2)),
        )
        for sku_id, qty in sorted(sku_qty.items(), key=lambda item: (meta[item[0]][0], item[0]))
    ]
