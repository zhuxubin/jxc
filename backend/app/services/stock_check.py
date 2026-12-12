"""盘点单、即时库存与库存流水查询。

盘点审核按**差异相对调整**（`qty += actual_qty - book_qty`），而不是把库存覆盖成实盘数：
`book_qty` 只是生成明细时的账面快照，草稿到审核之间若发生进销，相对调整才能保住期间的
真实变动。审核与采购/销售一致——先条件抢占 `status=0` 再锁定读明细，只 commit 一次。
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.errors import BizError
from app.models import Product, Sku, Stock, StockCheck, StockCheckItem, StockLog
from app.schemas.stock_check import (
    StockCheckIn,
    StockCheckItemOut,
    StockCheckOut,
    StockCheckScopeIn,
    StockListOut,
    StockLogOut,
)
from app.services.seq import next_no
from app.services.stock import adjust_stock, default_warehouse_id

INITIAL_BIZ_TYPE = "期初建账"
GAIN_BIZ_TYPE = "盘盈"
LOSS_BIZ_TYPE = "盘亏"


def _utc_now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def _item_out(row: StockCheckItem) -> StockCheckItemOut:
    return StockCheckItemOut(
        id=row.id,
        sku_id=row.sku_id,
        sku_name=row.sku_name,
        spec=row.spec,
        book_qty=float(row.book_qty),
        actual_qty=None if row.actual_qty is None else float(row.actual_qty),
        diff_qty=float(row.diff_qty),
    )


def to_check(row: StockCheck) -> StockCheckOut:
    return StockCheckOut(
        id=row.id,
        check_no=row.check_no,
        warehouse_id=row.warehouse_id,
        check_type=row.check_type,
        check_date=row.check_date,
        status=row.status,
        remark=row.remark,
        created_by=row.created_by,
        created_at=row.created_at,
        audited_at=row.audited_at,
        audited_by=row.audited_by,
        items=[_item_out(item) for item in sorted(row.items, key=lambda i: i.id)],
    )


def _check_stmt():
    # populate_existing：让审核/编辑后重新读取时刷新同一会话里的旧对象
    return (
        select(StockCheck)
        .options(selectinload(StockCheck.items))
        .execution_options(populate_existing=True)
    )


async def _get_check_row(db: AsyncSession, check_id: int) -> StockCheck:
    # 锁定读（当前读）：绕过 REPEATABLE READ 快照，读到抢占后已提交的最新表头
    row = (
        await db.execute(
            select(StockCheck)
            .where(StockCheck.id == check_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise BizError("盘点单不存在", 404)
    return row


async def _claim_draft_update(
    db: AsyncSession, check_id: int, values: dict[str, object]
) -> None:
    """条件 UPDATE 抢占草稿行，与审核的 `status=0` 抢占在同一把行锁上串行。

    MySQL 只把「值真的变了」的行计入 affected rows，所以 0 行时持锁复读一次，
    区分「已审核」（400）与「这次提交与原值完全一致」（放行）。
    """
    claimed = await db.execute(
        update(StockCheck).where(StockCheck.id == check_id, StockCheck.status == 0).values(**values)
    )
    if claimed.rowcount:
        return
    status = (
        await db.execute(
            select(StockCheck.status).where(StockCheck.id == check_id).with_for_update()
        )
    ).scalar_one_or_none()
    if status is None:
        raise BizError("盘点单不存在", 404)
    if status != 0:
        raise BizError("单据已审核，不可修改")


async def _delete_draft(db: AsyncSession, check_id: int) -> None:
    """`DELETE ... WHERE id=? AND status=0`：等待行锁后重新判定，已审核的单据删不掉。"""
    if (await db.execute(select(StockCheck.id).where(StockCheck.id == check_id))).first() is None:
        raise BizError("盘点单不存在", 404)
    removed = await db.execute(
        delete(StockCheck).where(StockCheck.id == check_id, StockCheck.status == 0)
    )
    if removed.rowcount:
        return
    if (await db.execute(select(StockCheck.id).where(StockCheck.id == check_id))).first() is None:
        raise BizError("盘点单不存在", 404)
    raise BizError("单据已审核，不可删除")


async def _guard_initial(db: AsyncSession) -> None:
    """期初建账只允许在一张干净账上做一次。"""
    flowed = (
        await db.execute(
            select(StockLog.id).where(StockLog.biz_type != INITIAL_BIZ_TYPE).limit(1)
        )
    ).first()
    if flowed is not None:
        raise BizError("已存在进销流水，不能再次期初建账")
    audited = (
        await db.execute(
            select(StockCheck.id)
            .where(StockCheck.check_type == 1, StockCheck.status == 1)
            .limit(1)
        )
    ).first()
    if audited is not None:
        raise BizError("已存在期初盘点单，不能再次期初建账")


async def _guard_initial_audit(db: AsyncSession, check_id: int) -> None:
    """审核时的期初复核：本单已被抢占为 status=1，所以查「另一张」已审核期初单。"""
    another = (
        await db.execute(
            select(StockCheck.id)
            .where(
                StockCheck.check_type == 1,
                StockCheck.status == 1,
                StockCheck.id != check_id,
            )
            .limit(1)
        )
    ).first()
    if another is not None:
        raise BizError("已存在期初建账单据")
    flowed = (
        await db.execute(
            select(StockLog.id).where(StockLog.biz_type != INITIAL_BIZ_TYPE).limit(1)
        )
    ).first()
    if flowed is not None:
        raise BizError("已存在进销流水，不能再次期初建账")


async def _scope_rows(
    db: AsyncSession, warehouse_id: int, scope: StockCheckScopeIn
) -> list:
    """按范围取启用商品/启用规格，库存行缺失时账面数按 0。"""
    qty = func.coalesce(Stock.qty, 0)
    conds = [Sku.status == 1, Product.status == 1]
    if scope.category_id is not None:
        conds.append(Product.category_id == scope.category_id)
    keyword = (scope.keyword or "").strip()
    if keyword:
        conds.append(
            or_(
                Sku.code.contains(keyword, autoescape=True),
                Product.name.contains(keyword, autoescape=True),
                Sku.spec.contains(keyword, autoescape=True),
            )
        )
    if scope.only_below_lower:
        conds.append(qty < Sku.stock_lower)
    return list(
        (
            await db.execute(
                select(Sku.id, Product.name, Sku.spec, qty.label("qty"))
                .join(Product, Product.id == Sku.product_id)
                .outerjoin(Stock, and_(Stock.sku_id == Sku.id, Stock.warehouse_id == warehouse_id))
                .where(*conds)
                .order_by(Sku.id)
            )
        ).all()
    )


async def _sku_snapshots(db: AsyncSession, sku_ids: list[int]) -> dict[int, tuple[str, str]]:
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


async def _stock_qty_map(
    db: AsyncSession, warehouse_id: int, sku_ids: list[int]
) -> dict[int, Decimal]:
    if not sku_ids:
        return {}
    rows = (
        await db.execute(
            select(Stock.sku_id, Stock.qty).where(
                Stock.warehouse_id == warehouse_id, Stock.sku_id.in_(set(sku_ids))
            )
        )
    ).all()
    return {row.sku_id: row.qty for row in rows}


def _item_values(
    sku_id: int, sku_name: str, spec: str, book_qty: Decimal, actual_qty: Decimal | None
) -> dict:
    book = Decimal(book_qty)
    actual = None if actual_qty is None else Decimal(actual_qty)
    return {
        "sku_id": sku_id,
        "sku_name": sku_name,
        "spec": spec,
        "book_qty": book,
        "actual_qty": actual,
        "diff_qty": Decimal("0") if actual is None else actual - book,
    }


async def _build_items(
    db: AsyncSession,
    warehouse_id: int,
    data: StockCheckIn,
) -> list[dict]:
    """按 scope 生成明细（账面取当前库存）；无 scope 时用传入 items。"""
    if data.scope is not None:
        scope_rows = await _scope_rows(db, warehouse_id, data.scope)
        if not scope_rows:
            raise BizError("范围内没有可盘点的规格")
        return [
            _item_values(row.id, row.name, row.spec, row.qty, None)
            for row in scope_rows
        ]

    if not data.items:
        raise BizError("请至少填写一行盘点明细")
    sku_ids = [line.sku_id for line in data.items]
    if len(set(sku_ids)) != len(sku_ids):
        raise BizError("盘点明细存在重复规格")
    snapshots = await _sku_snapshots(db, sku_ids)
    stocks = await _stock_qty_map(db, warehouse_id, sku_ids)
    rows = []
    for line in data.items:
        sku_name, spec = snapshots[line.sku_id]
        book = stocks.get(line.sku_id, Decimal("0"))
        rows.append(_item_values(line.sku_id, sku_name, spec, book, line.actual_qty))
    return rows


async def create_check(db: AsyncSession, data: StockCheckIn, created_by: int) -> StockCheckOut:
    if data.check_type == 1:
        await _guard_initial(db)
    warehouse_id = await default_warehouse_id(db)
    item_rows = await _build_items(db, warehouse_id, data)

    last_error: IntegrityError | None = None
    for _ in range(2):
        row = StockCheck(
            check_no=await next_no(db, "PD", StockCheck.check_no),
            warehouse_id=warehouse_id,
            check_type=data.check_type,
            check_date=data.check_date,
            status=0,
            remark=data.remark,
            created_by=created_by,
        )
        db.add(row)
        for values in item_rows:
            db.add(StockCheckItem(check=row, **values))
        try:
            await db.commit()
        except IntegrityError as exc:
            # 单号撞号（并发）时重取一次号
            last_error = exc
            await db.rollback()
            continue
        return await get_check(db, row.id)
    raise BizError("单号冲突，请重试") from last_error


async def get_check(db: AsyncSession, check_id: int) -> StockCheckOut:
    row = (await db.execute(_check_stmt().where(StockCheck.id == check_id))).scalar_one_or_none()
    if row is None:
        raise BizError("盘点单不存在", 404)
    return to_check(row)


async def list_checks(
    db: AsyncSession,
    *,
    keyword: str | None,
    status: int | None,
    check_type: int | None,
    start_date: date | None,
    end_date: date | None,
    offset: int,
    limit: int,
) -> tuple[list[StockCheckOut], int]:
    conds = []
    if keyword:
        conds.append(StockCheck.check_no.contains(keyword, autoescape=True))
    if status is not None:
        conds.append(StockCheck.status == status)
    if check_type is not None:
        conds.append(StockCheck.check_type == check_type)
    if start_date is not None:
        conds.append(StockCheck.check_date >= start_date)
    if end_date is not None:
        conds.append(StockCheck.check_date <= end_date)

    total = (
        await db.execute(select(func.count()).select_from(StockCheck).where(*conds))
    ).scalar_one()
    rows = (
        await db.execute(
            _check_stmt().where(*conds).order_by(StockCheck.id.desc()).offset(offset).limit(limit)
        )
    ).scalars()
    return [to_check(row) for row in rows], total


async def update_check(
    db: AsyncSession, check_id: int, data: StockCheckIn
) -> StockCheckOut:
    """保存草稿：按 `sku_id` 就地更新实盘数量并重算差异，未提交的明细保持原值。

    整单替换会让「范围生成 300 行、前端只回填 200 行」的剩余行被静默删掉并按已盘点审核，
    所以这里只认 payload 里的行，`scope` 仅在创建时生效。
    """
    if data.check_type == 1:
        await _guard_initial(db)

    sku_ids = [line.sku_id for line in data.items]
    if len(set(sku_ids)) != len(sku_ids):
        raise BizError("盘点明细存在重复规格")

    await _claim_draft_update(
        db,
        check_id,
        {"check_type": data.check_type, "check_date": data.check_date, "remark": data.remark},
    )
    # 锁定读（当前读）：并发编辑已被行锁挡在抢占之后，避免按 RR 快照里的旧明细重算差异
    existing = list(
        (
            await db.execute(
                select(StockCheckItem)
                .where(StockCheckItem.check_id == check_id)
                .order_by(StockCheckItem.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    by_sku = {item.sku_id: item for item in existing}
    unknown = [sku_id for sku_id in sku_ids if sku_id not in by_sku]
    if unknown:
        raise BizError(f"规格不在盘点明细中：{', '.join(str(sku_id) for sku_id in unknown)}")

    for line in data.items:
        item = by_sku[line.sku_id]
        actual = None if line.actual_qty is None else Decimal(line.actual_qty)
        item.actual_qty = actual
        item.diff_qty = Decimal("0") if actual is None else actual - Decimal(item.book_qty)
    await db.commit()
    return await get_check(db, check_id)


async def delete_check(db: AsyncSession, check_id: int) -> None:
    await _delete_draft(db, check_id)
    await db.commit()


async def audit_check(db: AsyncSession, check_id: int, audited_by: int) -> StockCheckOut:
    grabbed = await db.execute(
        update(StockCheck)
        .where(StockCheck.id == check_id, StockCheck.status == 0)
        .values(status=1, audited_at=_utc_now(), audited_by=audited_by)
    )
    if grabbed.rowcount == 0:
        if (
            await db.execute(select(StockCheck.id).where(StockCheck.id == check_id))
        ).first() is None:
            raise BizError("盘点单不存在", 404)
        raise BizError("单据已处理")

    # 抢占成功后才读明细且用锁定读（当前读），避免按 RR 快照里的旧明细调整库存
    row = await _get_check_row(db, check_id)
    items = list(
        (
            await db.execute(
                select(StockCheckItem)
                .where(StockCheckItem.check_id == check_id)
                .order_by(StockCheckItem.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )

    for index, item in enumerate(items, start=1):
        if item.actual_qty is None:
            raise BizError(f"第 {index} 行未填写实盘数量")

    # 期初不变量在审核时复核：草稿到审核之间可能又冒出别的期初单或进销流水
    if row.check_type == 1:
        await _guard_initial_audit(db, check_id)

    for item in items:
        diff_qty = Decimal(item.actual_qty) - Decimal(item.book_qty)
        item.diff_qty = diff_qty
        if diff_qty == 0:
            continue
        if row.check_type == 1:
            biz_type = INITIAL_BIZ_TYPE
        else:
            biz_type = GAIN_BIZ_TYPE if diff_qty > 0 else LOSS_BIZ_TYPE
        await adjust_stock(
            db,
            warehouse_id=row.warehouse_id,
            sku_id=item.sku_id,
            change_qty=diff_qty,
            biz_type=biz_type,
            biz_no=row.check_no,
            biz_date=row.check_date,
            created_by=audited_by,
        )
    await db.commit()
    return await get_check(db, check_id)


async def list_stock(
    db: AsyncSession,
    *,
    keyword: str | None,
    category_id: int | None,
    below_lower: bool,
    offset: int,
    limit: int,
) -> tuple[list[StockListOut], int]:
    """即时库存：只列启用商品 + 启用规格；无库存行的规格按现存量 0 出现。"""
    warehouse_id = await default_warehouse_id(db)
    qty = func.coalesce(Stock.qty, 0)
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
    if category_id is not None:
        conds.append(Product.category_id == category_id)
    if below_lower:
        conds.append(qty < Sku.stock_lower)

    stmt = (
        select(
            Sku.id.label("sku_id"),
            Product.name.label("product_name"),
            Sku.code.label("sku_code"),
            Sku.spec.label("spec"),
            Product.unit.label("unit"),
            qty.label("qty"),
            Sku.stock_lower.label("stock_lower"),
        )
        .join(Product, Product.id == Sku.product_id)
        .outerjoin(Stock, and_(Stock.sku_id == Sku.id, Stock.warehouse_id == warehouse_id))
        .where(*conds)
    )
    total = (
        await db.execute(select(func.count()).select_from(stmt.subquery()))
    ).scalar_one()
    rows = (
        await db.execute(
            stmt.order_by(Product.name, Sku.id).offset(offset).limit(limit)
        )
    ).all()
    return [
        StockListOut(
            sku_id=row.sku_id,
            product_name=row.product_name,
            sku_code=row.sku_code,
            spec=row.spec,
            unit=row.unit,
            qty=float(row.qty),
            stock_lower=float(row.stock_lower),
        )
        for row in rows
    ], total


async def list_logs(
    db: AsyncSession,
    *,
    sku_id: int | None,
    biz_type: str | None,
    biz_no: str | None,
    start_date: date | None,
    end_date: date | None,
    offset: int,
    limit: int,
) -> tuple[list[StockLogOut], int]:
    conds = []
    if sku_id is not None:
        conds.append(StockLog.sku_id == sku_id)
    if biz_type:
        conds.append(StockLog.biz_type == biz_type)
    if biz_no:
        conds.append(StockLog.biz_no == biz_no)
    if start_date is not None:
        conds.append(StockLog.biz_date >= start_date)
    if end_date is not None:
        conds.append(StockLog.biz_date <= end_date)

    total = (
        await db.execute(select(func.count()).select_from(StockLog).where(*conds))
    ).scalar_one()
    rows = (
        await db.execute(
            select(StockLog, Product.name, Sku.code, Sku.spec, Product.unit)
            .join(Sku, Sku.id == StockLog.sku_id)
            .join(Product, Product.id == Sku.product_id)
            .where(*conds)
            .order_by(StockLog.id.desc())
            .offset(offset)
            .limit(limit)
        )
    ).all()
    return [
        StockLogOut(
            id=log.id,
            sku_id=log.sku_id,
            product_name=product_name,
            sku_code=sku_code,
            spec=spec,
            unit=unit,
            biz_type=log.biz_type,
            biz_no=log.biz_no,
            biz_date=log.biz_date,
            change_qty=float(log.change_qty),
            before_qty=float(log.before_qty),
            after_qty=float(log.after_qty),
            amount=None if log.amount is None else float(log.amount),
            remark=log.remark,
            created_by=log.created_by,
            created_at=log.created_at,
        )
        for log, product_name, sku_code, spec, unit in rows
    ], total
