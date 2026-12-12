from datetime import date
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import SalesOrder, SalesOrderItem, Stock, StockLog
from app.schemas.sales import SalesOrderIn, SalesOrderItemIn
from app.services import sales as sales_svc
from app.services.stock import adjust_stock
from tests.factories import (
    login,
    make_category,
    make_customer,
    make_product,
    make_sku,
    make_user,
    make_warehouse,
)

BASE = "/api/sales"
BIZ_DATE = date(2026, 12, 11)


async def _admin(db: AsyncSession, client: AsyncClient):
    user = await make_user(db, "admin", superuser=True)
    return await login(client, "admin"), user


async def _fixtures(db: AsyncSession, created_by: int) -> tuple[int, int]:
    """主仓库 id + 库存 12 的「航空笼」规格 id（按箱采购，销售仍按基本单位）。"""
    warehouse = await make_warehouse(db)
    category = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=category.id)
    sku = await make_sku(
        db,
        product,
        code="S001",
        spec="60×45×50cm 灰色",
        purchase_unit="箱",
        purchase_ratio="6",
        retail_price="35",
    )
    await adjust_stock(
        db,
        warehouse_id=warehouse.id,
        sku_id=sku.id,
        change_qty=Decimal("12"),
        biz_type="期初",
        biz_no=None,
        biz_date=BIZ_DATE,
        created_by=created_by,
    )
    await db.commit()
    return warehouse.id, sku.id


def _line(sku_id: int, qty: object, unit_price: object) -> dict:
    return {"sku_id": sku_id, "qty": qty, "unit_price": unit_price}


def _order(items: list[dict], **over: object) -> dict:
    body: dict[str, object] = {
        "sales_date": BIZ_DATE.isoformat(),
        "pay_method": "cash",
        "items": items,
    }
    body.update(over)
    return body


async def _stock_qty(db: AsyncSession, warehouse_id: int, sku_id: int) -> Decimal:
    row = (
        await db.execute(
            select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
        )
    ).scalar_one_or_none()
    return row.qty if row else Decimal("0")


async def _logs(db: AsyncSession, sku_id: int) -> list[StockLog]:
    return list((await db.execute(select(StockLog).where(StockLog.sku_id == sku_id))).scalars())


async def test_sales_audit_deducts_and_sets_amounts(
    client: AsyncClient, db: AsyncSession
) -> None:
    h, admin = await _admin(db, client)
    warehouse_id, sku_id = await _fixtures(db, admin.id)

    r = await client.post(
        f"{BASE}/orders",
        json=_order([_line(sku_id, 3, 35)], discount_amount=5),
        headers=h,
    )
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["order_no"].startswith(f"XS{date.today():%Y%m%d}")
    assert order["warehouse_id"] == warehouse_id
    assert order["status"] == 0 and order["audited_at"] is None and order["audited_by"] is None
    assert order["sales_date"] == BIZ_DATE.isoformat()
    assert (order["customer_id"], order["customer_name"]) == (None, None)
    assert (order["total_amount"], order["discount_amount"]) == (105.0, 5.0)
    # 应付 = 合计 − 折扣；实收缺省等于应付
    assert (order["payable_amount"], order["paid_amount"]) == (100.0, 100.0)
    assert order["pay_method"] == "cash"

    item = order["items"][0]
    assert set(item) == {
        "id",
        "sku_id",
        "sku_name",
        "spec",
        "qty",
        "unit_price",
        "amount",
        "returned_qty",
    }
    assert (item["sku_name"], item["spec"]) == ("航空笼", "60×45×50cm 灰色")
    assert (item["qty"], item["unit_price"], item["amount"]) == (3.0, 35.0, 105.0)
    assert item["returned_qty"] == 0.0

    page = (await client.get(f"{BASE}/orders", params={"keyword": order["order_no"]}, headers=h)).json()
    assert page["total"] == 1 and page["items"][0]["id"] == order["id"]
    assert (await client.get(f"{BASE}/orders", params={"status": 1}, headers=h)).json()["total"] == 0
    assert (
        await client.get(
            f"{BASE}/orders",
            params={"start_date": BIZ_DATE.isoformat(), "end_date": BIZ_DATE.isoformat()},
            headers=h,
        )
    ).json()["total"] == 1

    r = await client.post(f"{BASE}/orders/{order['id']}/audit", headers=h)
    assert r.status_code == 200, r.text
    audited = r.json()
    assert audited["status"] == 1 and audited["audited_by"] == admin.id
    assert audited["audited_at"] is not None
    assert (audited["payable_amount"], audited["paid_amount"]) == (100.0, 100.0)

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("9")
    sales_logs = [log for log in await _logs(db, sku_id) if log.biz_type == "销售出库"]
    assert len(sales_logs) == 1
    log = sales_logs[0]
    assert (log.biz_no, log.biz_date) == (audited["order_no"], BIZ_DATE)
    assert (log.change_qty, log.amount) == (Decimal("-3"), Decimal("105"))
    assert (log.before_qty, log.after_qty) == (Decimal("12"), Decimal("9"))
    assert log.created_by == admin.id

    # 实收可改：只记录实收，不校验与应付相等
    r = await client.post(
        f"{BASE}/orders",
        json=_order([_line(sku_id, 3, 35)], discount_amount=5, paid_amount=90, pay_method="wechat"),
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert (r.json()["payable_amount"], r.json()["paid_amount"]) == (100.0, 90.0)
    assert r.json()["pay_method"] == "wechat"


async def test_insufficient_stock_rolls_back(client: AsyncClient, db: AsyncSession) -> None:
    h, admin = await _admin(db, client)
    warehouse_id, sku_id = await _fixtures(db, admin.id)

    r = await client.post(f"{BASE}/orders", json=_order([_line(sku_id, 100, 35)]), headers=h)
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]

    r = await client.post(f"{BASE}/orders/{order_id}/audit", headers=h)
    assert r.status_code == 400, r.text
    assert "库存不足" in r.json()["detail"]

    # 整单回滚：单据仍是草稿、无审核痕迹、库存不变、无销售流水
    r = await client.get(f"{BASE}/orders/{order_id}", headers=h)
    assert r.status_code == 200
    assert r.json()["status"] == 0
    assert r.json()["audited_at"] is None and r.json()["audited_by"] is None

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("12")
    assert [log.biz_type for log in await _logs(db, sku_id)] == ["期初"]


async def test_discount_over_total_400(client: AsyncClient, db: AsyncSession) -> None:
    h, admin = await _admin(db, client)
    _warehouse_id, sku_id = await _fixtures(db, admin.id)

    r = await client.post(
        f"{BASE}/orders",
        json=_order([_line(sku_id, 3, 35)], discount_amount=106),
        headers=h,
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "折扣不能超过合计"

    # 金额为负同样是 400 业务提示，而非落库
    r = await client.post(
        f"{BASE}/orders",
        json=_order([_line(sku_id, 3, 35)], discount_amount=-1),
        headers=h,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "折扣不能为负"

    r = await client.post(
        f"{BASE}/orders",
        json=_order([_line(sku_id, 3, 35)], paid_amount=-1),
        headers=h,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "实收不能为负"

    assert (await client.get(f"{BASE}/orders", headers=h)).json()["total"] == 0


async def test_sales_return_adds_back_and_caps(client: AsyncClient, db: AsyncSession) -> None:
    h, admin = await _admin(db, client)
    warehouse_id, sku_id = await _fixtures(db, admin.id)

    r = await client.post(f"{BASE}/orders", json=_order([_line(sku_id, 3, 35)]), headers=h)
    assert r.status_code == 201, r.text
    order = r.json()
    order_item_id = order["items"][0]["id"]
    assert (await client.post(f"{BASE}/orders/{order['id']}/audit", headers=h)).status_code == 200

    def _return(items: list[dict], **over: object) -> dict:
        body: dict[str, object] = {
            "sales_order_id": order["id"],
            "return_date": "2026-12-12",
            "items": items,
        }
        body.update(over)
        return body

    r = await client.get(f"{BASE}/orders/{order['id']}/returnable", headers=h)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert set(rows[0]) == {
        "sales_order_item_id",
        "sku_id",
        "sku_name",
        "spec",
        "unit_price",
        "ordered_qty",
        "returned_qty",
        "remaining_qty",
    }
    assert rows[0]["sales_order_item_id"] == order_item_id
    assert (rows[0]["unit_price"], rows[0]["ordered_qty"]) == (35.0, 3.0)
    assert (rows[0]["returned_qty"], rows[0]["remaining_qty"]) == (0.0, 3.0)

    # 退 1 个：单价默认取原行，退款金额默认等于合计
    r = await client.post(
        f"{BASE}/returns",
        json=_return([{"sales_order_item_id": order_item_id, "qty": 1}]),
        headers=h,
    )
    assert r.status_code == 201, r.text
    ret = r.json()
    assert ret["return_no"].startswith(f"XT{date.today():%Y%m%d}")
    assert ret["sales_order_id"] == order["id"]
    assert ret["sales_order_no"] == order["order_no"]
    assert ret["warehouse_id"] == warehouse_id and ret["status"] == 0
    assert (ret["customer_id"], ret["customer_name"]) == (None, None)
    assert (ret["total_amount"], ret["refund_amount"]) == (35.0, 35.0)
    assert (ret["items"][0]["unit_price"], ret["items"][0]["qty"]) == (35.0, 1.0)

    assert (await client.post(f"{BASE}/returns/{ret['id']}/audit", headers=h)).status_code == 200

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("10")
    return_logs = [log for log in await _logs(db, sku_id) if log.biz_type == "销售退货"]
    assert len(return_logs) == 1
    assert return_logs[0].biz_no == ret["return_no"]
    assert (return_logs[0].change_qty, return_logs[0].amount) == (Decimal("1"), Decimal("35"))
    assert return_logs[0].biz_date == date(2026, 12, 12)

    rows = (await client.get(f"{BASE}/orders/{order['id']}/returnable", headers=h)).json()
    assert (rows[0]["returned_qty"], rows[0]["remaining_qty"]) == (1.0, 2.0)

    # 再退 4 个超过剩余 2 个 → 400，且指出超量行
    r = await client.post(
        f"{BASE}/returns",
        json=_return([{"sales_order_item_id": order_item_id, "qty": 4}]),
        headers=h,
    )
    assert r.status_code == 400, r.text
    detail = r.json()["detail"]
    assert "航空笼 60×45×50cm 灰色" in detail and "可退 2" in detail

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("10")
    assert len([log for log in await _logs(db, sku_id) if log.biz_type == "销售退货"]) == 1
    original = await db.get(SalesOrderItem, order_item_id)
    assert original is not None and original.returned_qty == Decimal("1")


async def test_walkin_customer_null(client: AsyncClient, db: AsyncSession) -> None:
    h, admin = await _admin(db, client)
    _warehouse_id, sku_id = await _fixtures(db, admin.id)

    # 不传 customer_id / customer_name → 散客，回包两者为 null
    r = await client.post(f"{BASE}/orders", json=_order([_line(sku_id, 1, 35)]), headers=h)
    assert r.status_code == 201, r.text
    assert (r.json()["customer_id"], r.json()["customer_name"]) == (None, None)

    # 传了 customer_id 就必须存在
    r = await client.post(
        f"{BASE}/orders", json=_order([_line(sku_id, 1, 35)], customer_id=9999), headers=h
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "客户不存在"

    # 客户名快照优先取客户档案名，忽略前端传来的 customer_name
    customer = await make_customer(db, "王阿姨")
    r = await client.post(
        f"{BASE}/orders",
        json=_order([_line(sku_id, 1, 35)], customer_id=customer.id, customer_name="乱填的名字"),
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert (r.json()["customer_id"], r.json()["customer_name"]) == (customer.id, "王阿姨")

    page = (await client.get(f"{BASE}/orders", params={"keyword": "王阿姨"}, headers=h)).json()
    assert page["total"] == 1
    assert (
        await client.get(f"{BASE}/orders", params={"customer_id": customer.id}, headers=h)
    ).json()["total"] == 1


async def test_audit_uses_latest_details_after_rr_snapshot(db: AsyncSession) -> None:
    """回归：会话 A 已建立 RR 快照后会话 B 改了明细，审核必须按新明细出库。

    审核事务里最先落地的一致读常常是鉴权查询，快照早于抢占；若用普通 SELECT 读明细，
    会按旧明细（1 个）而不是新明细（2 个）扣库存。锁定读（当前读）才能拿到最新明细。
    """
    warehouse = await make_warehouse(db)
    category = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=category.id)
    sku = await make_sku(db, product, code="S001", spec="60×45×50cm 灰色", retail_price="35")
    admin = await make_user(db, "admin", superuser=True)
    warehouse_id, sku_id = warehouse.id, sku.id
    await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal("12"),
        biz_type="期初",
        biz_no=None,
        biz_date=BIZ_DATE,
        created_by=admin.id,
    )
    await db.commit()

    order = await sales_svc.create_order(
        db,
        SalesOrderIn(
            sales_date=BIZ_DATE,
            pay_method="cash",
            items=[SalesOrderItemIn(sku_id=sku_id, qty=Decimal("1"), unit_price=Decimal("10"))],
        ),
        admin.id,
    )

    # 会话 A 的一次普通读：REPEATABLE READ 快照在此刻建立
    stale = (await db.execute(select(SalesOrder.id).where(SalesOrder.id == order.id))).first()
    assert stale is not None

    other = async_sessionmaker(db.bind, expire_on_commit=False)
    async with other() as session_b:
        await sales_svc.update_order(
            session_b,
            order.id,
            SalesOrderIn(
                sales_date=BIZ_DATE,
                pay_method="cash",
                items=[
                    SalesOrderItemIn(sku_id=sku_id, qty=Decimal("2"), unit_price=Decimal("10"))
                ],
            ),
        )

    audited = await sales_svc.audit_order(db, order.id, admin.id)
    assert audited.total_amount == 20.0 and audited.payable_amount == 20.0
    assert (audited.items[0].qty, audited.items[0].amount) == (2.0, 20.0)

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("10")
    sales_logs = [log for log in await _logs(db, sku_id) if log.biz_type == "销售出库"]
    assert len(sales_logs) == 1
    assert (sales_logs[0].change_qty, sales_logs[0].amount) == (Decimal("-2"), Decimal("20"))
