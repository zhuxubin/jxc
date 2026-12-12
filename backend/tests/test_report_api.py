from datetime import date
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Stock
from app.services.stock import adjust_stock
from tests.factories import (
    login,
    make_category,
    make_product,
    make_sku,
    make_supplier,
    make_user,
    make_warehouse,
)

BASE = "/api/reports"


async def _admin(db: AsyncSession, client: AsyncClient):
    user = await make_user(db, "admin", superuser=True)
    return await login(client, "admin"), user


async def _cage(db: AsyncSession):
    """主仓库 + 航空笼规格：按箱采购（1 箱 6 个），参考进价 20/个，零售 35/个。"""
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
        purchase_price="20",
        retail_price="35",
    )
    return warehouse, category, product, sku


async def _initial_check(
    client: AsyncClient,
    headers: dict[str, str],
    items: list[dict],
    check_date: str = "2026-12-01",
) -> dict:
    r = await client.post(
        "/api/stock/checks",
        json={"check_type": 1, "check_date": check_date, "items": items},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    check = r.json()
    audited = await client.post(f"/api/stock/checks/{check['id']}/audit", headers=headers)
    assert audited.status_code == 200, audited.text
    return check


async def _purchase(
    client: AsyncClient,
    headers: dict[str, str],
    supplier_id: int,
    items: list[dict],
    order_date: str,
) -> dict:
    r = await client.post(
        "/api/purchase/orders",
        json={"supplier_id": supplier_id, "order_date": order_date, "items": items},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    order = r.json()
    audited = await client.post(f"/api/purchase/orders/{order['id']}/audit", headers=headers)
    assert audited.status_code == 200, audited.text
    return order


async def _sale(
    client: AsyncClient,
    headers: dict[str, str],
    items: list[dict],
    sales_date: str,
    **over: object,
) -> dict:
    body: dict[str, object] = {"sales_date": sales_date, "pay_method": "cash", "items": items}
    body.update(over)
    r = await client.post("/api/sales/orders", json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()


async def _audit_sale(client: AsyncClient, headers: dict[str, str], order_id: int) -> None:
    r = await client.post(f"/api/sales/orders/{order_id}/audit", headers=headers)
    assert r.status_code == 200, r.text


async def _stock_qty(db: AsyncSession, warehouse_id: int, sku_id: int) -> Decimal:
    row = (
        await db.execute(
            select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
        )
    ).scalar_one_or_none()
    return row.qty if row else Decimal("0")


async def test_inout_matches_stock(client: AsyncClient, db: AsyncSession) -> None:
    """期初 10、采购 +12、销售 -3、退货 +1：opening=0、in=23、out=3、closing=20。"""
    h, _admin_user = await _admin(db, client)
    warehouse, category, _product, sku = await _cage(db)
    supplier = await make_supplier(db)

    await _initial_check(client, h, [{"sku_id": sku.id, "actual_qty": "10"}])
    await _purchase(
        client,
        h,
        supplier.id,
        [{"sku_id": sku.id, "qty": "2", "unit_price": "120"}],
        "2026-12-02",
    )
    order = await _sale(client, h, [{"sku_id": sku.id, "qty": "3", "unit_price": "35"}], "2026-12-03")
    await _audit_sale(client, h, order["id"])

    r = await client.post(
        "/api/sales/returns",
        json={
            "sales_order_id": order["id"],
            "return_date": "2026-12-04",
            "items": [{"sales_order_item_id": order["items"][0]["id"], "qty": 1}],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert (
        await client.post(f"/api/sales/returns/{r.json()['id']}/audit", headers=h)
    ).status_code == 200

    r = await client.get(
        f"{BASE}/inout",
        params={"start_date": "2026-12-01", "end_date": "2026-12-10"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    row = rows[0]
    assert set(row) == {
        "sku_id",
        "product_name",
        "sku_code",
        "spec",
        "unit",
        "opening_qty",
        "in_qty",
        "out_qty",
        "closing_qty",
        "purchase_amount",
        "sales_amount",
        "gross_profit",
    }
    assert (row["sku_id"], row["product_name"], row["sku_code"], row["spec"], row["unit"]) == (
        sku.id,
        "航空笼",
        "S001",
        "60×45×50cm 灰色",
        "个",
    )
    # 期初建账 10 计入入库列；期末 = 期初 + 入库 − 出库
    assert (row["opening_qty"], row["in_qty"], row["out_qty"], row["closing_qty"]) == (
        0.0,
        23.0,
        3.0,
        20.0,
    )
    # 采购金额取流水金额（2 箱 × 120）；毛利 = 销售金额 − 销售数量 × 参考进价
    assert (row["purchase_amount"], row["sales_amount"], row["gross_profit"]) == (
        240.0,
        105.0,
        45.0,
    )

    await db.rollback()
    assert await _stock_qty(db, warehouse.id, sku.id) == Decimal("20")

    # 关键词 / 分类过滤按规格补名称后生效
    keyword_rows = (
        await client.get(
            f"{BASE}/inout",
            params={"start_date": "2026-12-01", "end_date": "2026-12-10", "keyword": "航空"},
            headers=h,
        )
    ).json()
    assert [row["sku_id"] for row in keyword_rows] == [sku.id]
    category_rows = (
        await client.get(f"{BASE}/inout", params={"category_id": category.id}, headers=h)
    ).json()
    assert [row["sku_id"] for row in category_rows] == [sku.id]

    # 报表按全部仓库聚合：期末之和 == Σ biz_stock.qty（跨仓库求和，不只默认仓）
    extra_warehouse = await make_warehouse(db, name="备用仓", is_default=0)
    await adjust_stock(
        db,
        warehouse_id=extra_warehouse.id,
        sku_id=sku.id,
        change_qty=Decimal("4"),
        biz_type="采购入库",
        biz_no="CG202612050009",
        biz_date=date(2026, 12, 5),
        created_by=1,
    )
    await db.commit()
    await db.rollback()
    rows = (
        await client.get(
            f"{BASE}/inout",
            params={"start_date": "2026-12-01", "end_date": "2026-12-10"},
            headers=h,
        )
    ).json()
    total_stock = (
        await db.execute(select(func.coalesce(func.sum(Stock.qty), 0)))
    ).scalar_one()
    assert float(total_stock) == 24.0
    assert sum(row["closing_qty"] for row in rows) == float(total_stock)


async def test_backdated_order_counts_in_biz_date_period(client: AsyncClient, db: AsyncSession) -> None:
    """单据按业务日期归期：创建时间在 12-11，但 12-05 的采购属于 12-01~12-06。"""
    h, _admin_user = await _admin(db, client)
    _warehouse, _category, _product, sku = await _cage(db)
    supplier = await make_supplier(db)
    await _purchase(
        client,
        h,
        supplier.id,
        [{"sku_id": sku.id, "qty": "2", "unit_price": "120"}],
        "2026-12-05",
    )

    r = await client.get(
        f"{BASE}/inout",
        params={"start_date": "2026-12-01", "end_date": "2026-12-06"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert (rows[0]["opening_qty"], rows[0]["in_qty"], rows[0]["out_qty"]) == (0.0, 12.0, 0.0)
    assert rows[0]["closing_qty"] == 12.0

    # 业务日期之前的区间不受影响
    r = await client.get(
        f"{BASE}/inout",
        params={"start_date": "2026-11-01", "end_date": "2026-12-04"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json() == []

    # 区间之后：只有期初（biz_date < start），无本期进出
    r = await client.get(
        f"{BASE}/inout",
        params={"start_date": "2026-12-07", "end_date": "2026-12-10"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert (rows[0]["opening_qty"], rows[0]["in_qty"], rows[0]["out_qty"]) == (12.0, 0.0, 0.0)
    assert rows[0]["closing_qty"] == 12.0


async def test_sales_report_group_by_day_and_sku(client: AsyncClient, db: AsyncSession) -> None:
    """按日金额取实收；按规格把实收按行金额占比分摊回明细，两张表金额合计一致。"""
    h, _admin_user = await _admin(db, client)
    _warehouse, category, _product, sku = await _cage(db)
    leash_product = await make_product(db, code="P002", name="牵引绳", category_id=category.id)
    leash = await make_sku(
        db,
        leash_product,
        code="S002",
        spec="2 米",
        purchase_unit=None,
        purchase_ratio="1",
        purchase_price="10",
        retail_price="35",
    )
    await _initial_check(
        client,
        h,
        [
            {"sku_id": sku.id, "actual_qty": "100"},
            {"sku_id": leash.id, "actual_qty": "100"},
        ],
    )

    first = await _sale(
        client,
        h,
        [{"sku_id": sku.id, "qty": "2", "unit_price": "35"}],
        "2026-12-05",
        discount_amount=5,
    )
    await _audit_sale(client, h, first["id"])
    second = await _sale(
        client,
        h,
        [
            {"sku_id": sku.id, "qty": "3", "unit_price": "35"},
            {"sku_id": leash.id, "qty": "1", "unit_price": "35"},
        ],
        "2026-12-06",
    )
    await _audit_sale(client, h, second["id"])
    # 两行折 0.01：分摊时每行 35.00，尾差 −0.01 补到最后一行（牵引绳 34.99）
    third = await _sale(
        client,
        h,
        [
            {"sku_id": sku.id, "qty": "1", "unit_price": "35"},
            {"sku_id": leash.id, "qty": "1", "unit_price": "35"},
        ],
        "2026-12-08",
        discount_amount="0.01",
    )
    await _audit_sale(client, h, third["id"])
    draft = await _sale(client, h, [{"sku_id": sku.id, "qty": "9", "unit_price": "35"}], "2026-12-07")

    r = await client.get(
        f"{BASE}/sales",
        params={"start_date": "2026-12-01", "end_date": "2026-12-10", "group_by": "day"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    days = r.json()
    assert [row["sales_date"] for row in days] == ["2026-12-05", "2026-12-06", "2026-12-08"]
    assert set(days[0]) == {"sales_date", "order_count", "qty", "amount"}
    # 12-05 合计 70、抹零 5 → 实收 65
    assert (days[0]["order_count"], days[0]["qty"], days[0]["amount"]) == (1, 2.0, 65.0)
    assert (days[1]["order_count"], days[1]["qty"], days[1]["amount"]) == (1, 4.0, 140.0)
    assert (days[2]["order_count"], days[2]["qty"], days[2]["amount"]) == (1, 2.0, 69.99)

    r = await client.get(
        f"{BASE}/sales",
        params={"start_date": "2026-12-01", "end_date": "2026-12-10", "group_by": "sku"},
        headers=h,
    )
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 2
    assert set(rows[0]) == {
        "sku_id",
        "product_name",
        "spec",
        "qty",
        "amount",
        "gross_profit",
    }
    by_sku = {row["sku_id"]: row for row in rows}
    assert (by_sku[sku.id]["product_name"], by_sku[sku.id]["spec"]) == ("航空笼", "60×45×50cm 灰色")
    # 65（折后）+ 105 + 35.00 分摊 = 205；毛利 = 分摊金额 − 数量 × 当前参考进价
    assert (by_sku[sku.id]["qty"], by_sku[sku.id]["amount"]) == (6.0, 205.0)
    assert by_sku[sku.id]["gross_profit"] == 85.0
    assert (by_sku[leash.id]["qty"], by_sku[leash.id]["amount"]) == (2.0, 69.99)
    assert by_sku[leash.id]["gross_profit"] == 49.99

    # 对账：按日实收合计 == 按规格分摊金额合计
    assert sum(row["amount"] for row in days) == sum(row["amount"] for row in rows) == 274.99

    # 草稿单既不进按日也不进按规格
    assert draft["status"] == 0
    assert (
        await client.get(
            f"{BASE}/sales",
            params={"start_date": "2026-12-07", "end_date": "2026-12-07", "group_by": "day"},
            headers=h,
        )
    ).json() == []
