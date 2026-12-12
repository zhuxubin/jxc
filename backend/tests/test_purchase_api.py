from datetime import date
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import BizError
from app.models import (
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseReturn,
    PurchaseReturnItem,
    Stock,
    StockLog,
)
from app.schemas.purchase import (
    PurchaseOrderIn,
    PurchaseOrderItemIn,
    PurchaseReturnIn,
    PurchaseReturnItemIn,
)
from app.services import purchase as purchase_svc
from tests.factories import (
    login,
    make_category,
    make_product,
    make_sku,
    make_supplier,
    make_user,
    make_warehouse,
)

BASE = "/api/purchase"
BIZ_DATE = date(2026, 12, 11)


async def _admin(db: AsyncSession, client: AsyncClient):
    user = await make_user(db, "admin", superuser=True)
    return await login(client, "admin"), user


async def _fixtures(db: AsyncSession) -> tuple[int, int, int, int]:
    """主仓库 id + 供应商 id + 分类 id + 「航空笼」按箱采购的规格 id（1 箱 = 6 个）。"""
    warehouse = await make_warehouse(db)
    supplier = await make_supplier(db, "杭州宠物")
    category = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=category.id)
    box = await make_sku(
        db,
        product,
        code="S001",
        spec="60×45×50cm 灰色",
        purchase_unit="箱",
        purchase_ratio="6",
        purchase_price="120",
    )
    return warehouse.id, supplier.id, category.id, box.id


def _line(sku_id: int, qty: object, unit_price: object, **over: object) -> dict:
    body: dict[str, object] = {"sku_id": sku_id, "qty": qty, "unit_price": unit_price}
    body.update(over)
    return body


def _order(supplier_id: int, items: list[dict], **over: object) -> dict:
    body: dict[str, object] = {
        "supplier_id": supplier_id,
        "order_date": BIZ_DATE.isoformat(),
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


async def test_create_audit_increments_stock(client: AsyncClient, db: AsyncSession) -> None:
    h, admin = await _admin(db, client)
    warehouse_id, supplier_id, _category_id, sku_id = await _fixtures(db)

    r = await client.post(
        f"{BASE}/orders", json=_order(supplier_id, [_line(sku_id, 2, 120)]), headers=h
    )
    assert r.status_code == 201, r.text
    order = r.json()
    assert order["order_no"].startswith(f"CG{date.today():%Y%m%d}")
    assert order["warehouse_id"] == warehouse_id
    assert order["supplier_id"] == supplier_id and order["supplier_name"] == "杭州宠物"
    assert order["status"] == 0 and order["audited_at"] is None and order["audited_by"] is None
    assert order["order_date"] == BIZ_DATE.isoformat()
    assert order["total_amount"] == 240.0

    item = order["items"][0]
    assert (item["sku_name"], item["spec"], item["unit"], item["ratio"]) == (
        "航空笼",
        "60×45×50cm 灰色",
        "箱",
        6.0,
    )
    assert (item["qty"], item["base_qty"], item["unit_price"], item["amount"]) == (
        2.0,
        12.0,
        120.0,
        240.0,
    )
    assert item["returned_base_qty"] == 0.0

    r = await client.get(f"{BASE}/orders", params={"keyword": "杭州"}, headers=h)
    assert r.status_code == 200
    page = r.json()
    assert page["total"] == 1 and page["items"][0]["id"] == order["id"]
    assert (await client.get(f"{BASE}/orders", params={"status": 1}, headers=h)).json()["total"] == 0
    assert (
        await client.get(f"{BASE}/orders", params={"supplier_id": supplier_id}, headers=h)
    ).json()["total"] == 1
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

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("12")
    logs = await _logs(db, sku_id)
    assert len(logs) == 1
    log = logs[0]
    assert (log.biz_type, log.biz_no) == ("采购入库", audited["order_no"])
    assert (log.change_qty, log.amount) == (Decimal("12"), Decimal("240"))
    assert (log.before_qty, log.after_qty) == (Decimal("0"), Decimal("12"))
    assert log.biz_date == BIZ_DATE and log.created_by == admin.id

    r = await client.get(f"{BASE}/orders/{order['id']}", headers=h)
    assert r.status_code == 200 and r.json()["status"] == 1
    assert r.json()["items"][0]["base_qty"] == 12.0


async def test_audit_twice_400(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, supplier_id, _category_id, sku_id = await _fixtures(db)

    r = await client.post(
        f"{BASE}/orders", json=_order(supplier_id, [_line(sku_id, 2, 120)]), headers=h
    )
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]
    assert (await client.post(f"{BASE}/orders/{order_id}/audit", headers=h)).status_code == 200

    r = await client.post(f"{BASE}/orders/{order_id}/audit", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "单据已处理"

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("12")
    assert len(await _logs(db, sku_id)) == 1


async def test_draft_edit_and_delete(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, supplier_id, _category_id, sku_id = await _fixtures(db)

    r = await client.post(
        f"{BASE}/orders", json=_order(supplier_id, [_line(sku_id, 1, 100)]), headers=h
    )
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["total_amount"] == 100.0

    r = await client.put(
        f"{BASE}/orders/{draft['id']}",
        json=_order(supplier_id, [_line(sku_id, 3, 50)], remark="改过"),
        headers=h,
    )
    assert r.status_code == 200, r.text
    updated = r.json()
    assert updated["order_no"] == draft["order_no"]  # 单号不随编辑变化
    assert updated["remark"] == "改过" and updated["total_amount"] == 150.0
    assert len(updated["items"]) == 1
    line = updated["items"][0]
    assert (line["qty"], line["base_qty"], line["amount"]) == (3.0, 18.0, 150.0)

    assert (await client.delete(f"{BASE}/orders/{draft['id']}", headers=h)).status_code == 204
    r = await client.get(f"{BASE}/orders/{draft['id']}", headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "采购单不存在"

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("0")
    assert await _logs(db, sku_id) == []

    # 已审核：不可改、不可删
    r = await client.post(
        f"{BASE}/orders", json=_order(supplier_id, [_line(sku_id, 2, 120)]), headers=h
    )
    audited_id = r.json()["id"]
    assert (await client.post(f"{BASE}/orders/{audited_id}/audit", headers=h)).status_code == 200

    r = await client.put(
        f"{BASE}/orders/{audited_id}", json=_order(supplier_id, [_line(sku_id, 1, 10)]), headers=h
    )
    assert r.status_code == 400 and r.json()["detail"] == "单据已审核，不可修改"
    r = await client.delete(f"{BASE}/orders/{audited_id}", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "单据已审核，不可删除"

    r = await client.get(f"{BASE}/orders/{audited_id}", headers=h)
    assert r.json()["total_amount"] == 240.0 and len(r.json()["items"]) == 1

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("12")
    assert len(await _logs(db, sku_id)) == 1


async def test_return_capped_by_original_qty(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, supplier_id, category_id, _box_sku_id = await _fixtures(db)
    product = await make_product(db, code="P002", name="猫砂盆", category_id=category_id)
    cage = await make_sku(
        db, product, code="S002", spec="大号", purchase_unit=None, purchase_ratio="1"
    )
    bowl = await make_sku(
        db, product, code="S003", spec="中号", purchase_unit=None, purchase_ratio="1"
    )
    cage_id, bowl_id = cage.id, bowl.id

    r = await client.post(
        f"{BASE}/orders",
        json=_order(supplier_id, [_line(cage_id, 12, 10), _line(bowl_id, 12, 20)]),
        headers=h,
    )
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]
    items = {item["sku_id"]: item for item in r.json()["items"]}
    assert (await client.post(f"{BASE}/orders/{order_id}/audit", headers=h)).status_code == 200

    def _return(items_body: list[dict], **over: object) -> dict:
        body: dict[str, object] = {
            "purchase_order_id": order_id,
            "return_date": "2026-12-12",
            "items": items_body,
        }
        body.update(over)
        return body

    # 退 5 个：单价默认取原行、金额随数量重算
    r = await client.post(
        f"{BASE}/returns",
        json=_return([{"purchase_order_item_id": items[cage_id]["id"], "qty": 5}]),
        headers=h,
    )
    assert r.status_code == 201, r.text
    ret = r.json()
    assert ret["return_no"].startswith(f"CT{date.today():%Y%m%d}")
    assert ret["purchase_order_id"] == order_id and ret["supplier_id"] == supplier_id
    assert ret["warehouse_id"] == warehouse_id and ret["status"] == 0
    assert ret["total_amount"] == 50.0
    assert ret["items"][0]["unit_price"] == 10.0 and ret["items"][0]["base_qty"] == 5.0

    r = await client.post(f"{BASE}/returns/{ret['id']}/audit", headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == 1

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, cage_id) == Decimal("7")
    cage_logs = [log for log in await _logs(db, cage_id) if log.biz_type == "采购退货"]
    assert len(cage_logs) == 1
    assert cage_logs[0].biz_no == ret["return_no"]
    assert (cage_logs[0].change_qty, cage_logs[0].amount) == (Decimal("-5"), Decimal("50"))
    assert cage_logs[0].biz_date == date(2026, 12, 12)

    # 再退 8 个超过剩余 7 个 → 400，且指出超量行
    r = await client.post(
        f"{BASE}/returns",
        json=_return([{"purchase_order_item_id": items[cage_id]["id"], "qty": 8}]),
        headers=h,
    )
    assert r.status_code == 400
    detail = r.json()["detail"]
    assert "猫砂盆 大号" in detail and "可退 7" in detail

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, cage_id) == Decimal("7")
    assert len([log for log in await _logs(db, cage_id) if log.biz_type == "采购退货"]) == 1

    # 不同原明细行不共享额度：另一行退 8 个仍可，改单价后金额重算
    r = await client.post(
        f"{BASE}/returns",
        json=_return([{"purchase_order_item_id": items[bowl_id]["id"], "qty": 8, "unit_price": 12}]),
        headers=h,
    )
    assert r.status_code == 201, r.text
    ret2 = r.json()
    assert ret2["total_amount"] == 96.0 and ret2["items"][0]["unit_price"] == 12.0
    assert (await client.post(f"{BASE}/returns/{ret2['id']}/audit", headers=h)).status_code == 200

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, bowl_id) == Decimal("4")
    assert await _stock_qty(db, warehouse_id, cage_id) == Decimal("7")
    cage_item = await db.get(PurchaseOrderItem, items[cage_id]["id"])
    assert cage_item is not None and cage_item.returned_base_qty == Decimal("5")


async def test_returnable_endpoint(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    _warehouse_id, supplier_id, category_id, _box_sku_id = await _fixtures(db)
    unit_sku = await make_sku(
        db,
        await make_product(db, code="P002", name="牵引绳", category_id=category_id),
        code="S002",
        spec="2 米",
        purchase_unit=None,
        purchase_ratio="1",
    )
    unit_sku_id = unit_sku.id

    r = await client.post(
        f"{BASE}/orders", json=_order(supplier_id, [_line(unit_sku_id, 12, 10)]), headers=h
    )
    assert r.status_code == 201, r.text
    order = r.json()
    item_id = order["items"][0]["id"]

    # 草稿原单不可退货
    r = await client.get(f"{BASE}/orders/{order['id']}/returnable", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "原采购单未审核，不能退货"

    assert (await client.post(f"{BASE}/orders/{order['id']}/audit", headers=h)).status_code == 200

    r = await client.get(f"{BASE}/orders/{order['id']}/returnable", headers=h)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert len(rows) == 1
    assert set(rows[0]) == {
        "purchase_order_item_id",
        "sku_id",
        "sku_name",
        "spec",
        "unit",
        "ratio",
        "unit_price",
        "ordered_base_qty",
        "returned_base_qty",
        "remaining_base_qty",
    }
    assert rows[0]["purchase_order_item_id"] == item_id and rows[0]["sku_id"] == unit_sku_id
    assert (rows[0]["sku_name"], rows[0]["spec"], rows[0]["unit"]) == ("牵引绳", "2 米", "个")
    assert (rows[0]["ratio"], rows[0]["unit_price"]) == (1.0, 10.0)
    assert (
        rows[0]["ordered_base_qty"],
        rows[0]["returned_base_qty"],
        rows[0]["remaining_base_qty"],
    ) == (12.0, 0.0, 12.0)

    r = await client.post(
        f"{BASE}/returns",
        json={
            "purchase_order_id": order["id"],
            "return_date": "2026-12-12",
            "items": [{"purchase_order_item_id": item_id, "qty": 5}],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    assert (await client.post(f"{BASE}/returns/{r.json()['id']}/audit", headers=h)).status_code == 200

    rows = (await client.get(f"{BASE}/orders/{order['id']}/returnable", headers=h)).json()
    assert rows[0]["returned_base_qty"] == 5.0 and rows[0]["remaining_base_qty"] == 7.0
    assert rows[0]["ordered_base_qty"] == 12.0


async def test_audited_order_not_edited_or_deleted_after_stale_read(db: AsyncSession) -> None:
    """回归：会话 A 先读到草稿，随后单据被审核，A 的改/删必须被条件语句挡住。"""
    warehouse_id, supplier_id, _category_id, sku_id = await _fixtures(db)
    admin = await make_user(db, "admin", superuser=True)

    draft = await purchase_svc.create_order(
        db,
        PurchaseOrderIn(
            supplier_id=supplier_id,
            order_date=BIZ_DATE,
            items=[PurchaseOrderItemIn(sku_id=sku_id, qty=Decimal("1"), unit_price=Decimal("10"))],
        ),
        admin.id,
    )
    stale = await db.get(PurchaseOrder, draft.id)
    assert stale is not None and stale.status == 0  # 会话 A 的过期读

    other = async_sessionmaker(db.bind, expire_on_commit=False)
    async with other() as session_b:
        await purchase_svc.audit_order(session_b, draft.id, admin.id)

    with pytest.raises(BizError) as edit_exc:
        await purchase_svc.update_order(
            db,
            draft.id,
            PurchaseOrderIn(
                supplier_id=supplier_id,
                order_date=BIZ_DATE,
                items=[
                    PurchaseOrderItemIn(sku_id=sku_id, qty=Decimal("5"), unit_price=Decimal("10"))
                ],
            ),
        )
    assert edit_exc.value.detail == "单据已审核，不可修改"

    with pytest.raises(BizError) as delete_exc:
        await purchase_svc.delete_order(db, draft.id)
    assert delete_exc.value.detail == "单据已审核，不可删除"

    await db.rollback()
    row = await db.get(PurchaseOrder, draft.id)
    assert row is not None and row.status == 1
    items = list(
        (
            await db.execute(
                select(PurchaseOrderItem).where(PurchaseOrderItem.order_id == draft.id)
            )
        ).scalars()
    )
    assert len(items) == 1 and items[0].base_qty == Decimal("6")  # 明细没有被替换
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("6")
    assert [log.change_qty for log in await _logs(db, sku_id)] == [Decimal("6")]


async def test_audited_return_not_edited_or_deleted_after_stale_read(db: AsyncSession) -> None:
    """回归：退货单同样不允许在过期读之后被改或被删。"""
    warehouse_id, supplier_id, _category_id, sku_id = await _fixtures(db)
    admin = await make_user(db, "admin", superuser=True)

    order = await purchase_svc.create_order(
        db,
        PurchaseOrderIn(
            supplier_id=supplier_id,
            order_date=BIZ_DATE,
            items=[PurchaseOrderItemIn(sku_id=sku_id, qty=Decimal("2"), unit_price=Decimal("120"))],
        ),
        admin.id,
    )
    order = await purchase_svc.audit_order(db, order.id, admin.id)
    order_item_id = order.items[0].id

    draft = await purchase_svc.create_return(
        db,
        PurchaseReturnIn(
            purchase_order_id=order.id,
            return_date=BIZ_DATE,
            items=[PurchaseReturnItemIn(purchase_order_item_id=order_item_id, qty=Decimal("1"))],
        ),
        admin.id,
    )
    stale = await db.get(PurchaseReturn, draft.id)
    assert stale is not None and stale.status == 0  # 会话 A 的过期读

    other = async_sessionmaker(db.bind, expire_on_commit=False)
    async with other() as session_b:
        await purchase_svc.audit_return(session_b, draft.id, admin.id)

    with pytest.raises(BizError) as edit_exc:
        await purchase_svc.update_return(
            db,
            draft.id,
            PurchaseReturnIn(
                purchase_order_id=order.id,
                return_date=BIZ_DATE,
                items=[
                    PurchaseReturnItemIn(
                        purchase_order_item_id=order_item_id, qty=Decimal("0.5")
                    )
                ],
            ),
        )
    assert edit_exc.value.detail == "单据已审核，不可修改"

    with pytest.raises(BizError) as delete_exc:
        await purchase_svc.delete_return(db, draft.id)
    assert delete_exc.value.detail == "单据已审核，不可删除"

    await db.rollback()
    row = await db.get(PurchaseReturn, draft.id)
    assert row is not None and row.status == 1
    ret_items = list(
        (
            await db.execute(
                select(PurchaseReturnItem).where(PurchaseReturnItem.return_id == draft.id)
            )
        ).scalars()
    )
    assert len(ret_items) == 1 and ret_items[0].base_qty == Decimal("6")
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("6")  # 12 - 6
    original = await db.get(PurchaseOrderItem, order_item_id)
    assert original is not None and original.returned_base_qty == Decimal("6")


async def test_audit_uses_latest_details_after_rr_snapshot(db: AsyncSession) -> None:
    """回归：会话 A 已建立 RR 快照后会话 B 改了明细，审核必须按新明细入库（锁定读）。"""
    warehouse_id, supplier_id, category_id, _box_sku_id = await _fixtures(db)
    sku = await make_sku(
        db,
        await make_product(db, code="P002", name="猫砂盆", category_id=category_id),
        code="S002",
        spec="大号",
        purchase_unit=None,
        purchase_ratio="1",
    )
    admin = await make_user(db, "admin", superuser=True)
    sku_id = sku.id

    order = await purchase_svc.create_order(
        db,
        PurchaseOrderIn(
            supplier_id=supplier_id,
            order_date=BIZ_DATE,
            items=[PurchaseOrderItemIn(sku_id=sku_id, qty=Decimal("1"), unit_price=Decimal("10"))],
        ),
        admin.id,
    )

    # 会话 A 的一次普通读：REPEATABLE READ 快照在此刻建立
    stale = (await db.execute(select(PurchaseOrder.id).where(PurchaseOrder.id == order.id))).first()
    assert stale is not None

    other = async_sessionmaker(db.bind, expire_on_commit=False)
    async with other() as session_b:
        await purchase_svc.update_order(
            session_b,
            order.id,
            PurchaseOrderIn(
                supplier_id=supplier_id,
                order_date=BIZ_DATE,
                items=[
                    PurchaseOrderItemIn(sku_id=sku_id, qty=Decimal("2"), unit_price=Decimal("10"))
                ],
            ),
        )

    audited = await purchase_svc.audit_order(db, order.id, admin.id)
    assert audited.total_amount == 20.0
    assert (audited.items[0].qty, audited.items[0].base_qty) == (2.0, 2.0)

    await db.rollback()
    assert await _stock_qty(db, warehouse_id, sku_id) == Decimal("2")
    logs = await _logs(db, sku_id)
    assert len(logs) == 1
    assert (logs[0].change_qty, logs[0].amount) == (Decimal("2"), Decimal("20"))
