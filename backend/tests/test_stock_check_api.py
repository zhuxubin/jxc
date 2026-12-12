from datetime import date
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Stock, StockLog
from app.services.stock import adjust_stock
from tests.factories import (
    login,
    make_category,
    make_product,
    make_sku,
    make_user,
    make_warehouse,
)

BASE = "/api/stock"
BIZ_DATE = date(2026, 12, 11)


async def _admin(db: AsyncSession, client: AsyncClient):
    user = await make_user(db, "admin", superuser=True)
    return await login(client, "admin"), user


async def _fixtures(db: AsyncSession, *, stock_lower: str = "0") -> tuple[int, int, int]:
    """主仓库 id + 分类 id + 「航空笼 60×45×50cm 灰色」规格 id。"""
    warehouse = await make_warehouse(db)
    category = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=category.id)
    sku = await make_sku(
        db,
        product,
        code="S001",
        spec="60×45×50cm 灰色",
        purchase_unit=None,
        purchase_ratio="1",
        stock_lower=stock_lower,
    )
    return warehouse.id, category.id, sku.id


async def _seed_stock(
    db: AsyncSession,
    warehouse_id: int,
    sku_id: int,
    qty: object,
    *,
    biz_type: str = "采购入库",
    biz_no: str = "CG202612110001",
) -> None:
    """用库存内核造一条真实的现存量 + 流水。"""
    await adjust_stock(
        db,
        warehouse_id=warehouse_id,
        sku_id=sku_id,
        change_qty=Decimal(str(qty)),
        biz_type=biz_type,
        biz_no=biz_no,
        biz_date=BIZ_DATE,
        created_by=1,
    )
    await db.commit()


async def _qty(db: AsyncSession, warehouse_id: int, sku_id: int) -> Decimal:
    row = (
        await db.execute(
            select(Stock).where(Stock.warehouse_id == warehouse_id, Stock.sku_id == sku_id)
        )
    ).scalar_one_or_none()
    return row.qty if row else Decimal("0")


async def _logs(db: AsyncSession, sku_id: int) -> list[StockLog]:
    return list(
        (
            await db.execute(
                select(StockLog).where(StockLog.sku_id == sku_id).order_by(StockLog.id)
            )
        ).scalars()
    )


def _check(items: list[dict], **over: object) -> dict:
    body: dict[str, object] = {"check_date": BIZ_DATE.isoformat(), "items": items}
    body.update(over)
    return body


async def test_check_adjusts_by_diff(client: AsyncClient, db: AsyncSession) -> None:
    h, admin = await _admin(db, client)
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    await _seed_stock(db, warehouse_id, sku_id, "10")

    r = await client.post(
        f"{BASE}/checks", json=_check([{"sku_id": sku_id, "actual_qty": "8"}]), headers=h
    )
    assert r.status_code == 201, r.text
    check = r.json()
    assert check["check_no"].startswith(f"PD{date.today():%Y%m%d}")
    assert check["warehouse_id"] == warehouse_id and check["check_type"] == 0
    assert check["status"] == 0 and check["audited_at"] is None and check["audited_by"] is None
    assert check["check_date"] == BIZ_DATE.isoformat()
    item = check["items"][0]
    assert (item["sku_name"], item["spec"]) == ("航空笼", "60×45×50cm 灰色")
    assert (item["book_qty"], item["actual_qty"], item["diff_qty"]) == (10.0, 8.0, -2.0)

    r = await client.post(f"{BASE}/checks/{check['id']}/audit", headers=h)
    assert r.status_code == 200, r.text
    audited = r.json()
    assert audited["status"] == 1 and audited["audited_by"] == admin.id
    assert audited["audited_at"] is not None
    assert audited["items"][0]["diff_qty"] == -2.0

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("8")
    logs = await _logs(db, sku_id)
    assert len(logs) == 2
    log = logs[-1]
    assert (log.biz_type, log.biz_no) == ("盘亏", check["check_no"])
    assert (log.change_qty, log.before_qty, log.after_qty) == (
        Decimal("-2"),
        Decimal("10"),
        Decimal("8"),
    )
    assert log.amount is None and log.biz_date == BIZ_DATE and log.created_by == admin.id

    # 再审核一次：单据已处理，库存与流水不变
    r = await client.post(f"{BASE}/checks/{check['id']}/audit", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "单据已处理"
    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("8")
    assert len(await _logs(db, sku_id)) == 2

    # 流水查询：按规格倒序返回，带规格快照与前后结存
    r = await client.get(f"{BASE}/logs", params={"sku_id": sku_id}, headers=h)
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["total"] == 2
    first = page["items"][0]
    assert first["biz_type"] == "盘亏" and first["biz_no"] == check["check_no"]
    assert (first["change_qty"], first["before_qty"], first["after_qty"]) == (-2.0, 10.0, 8.0)
    assert (first["product_name"], first["sku_code"], first["spec"]) == (
        "航空笼",
        "S001",
        "60×45×50cm 灰色",
    )
    assert first["amount"] is None and first["biz_date"] == BIZ_DATE.isoformat()
    assert (
        await client.get(f"{BASE}/logs", params={"biz_type": "盘亏"}, headers=h)
    ).json()["total"] == 1
    assert (
        await client.get(f"{BASE}/logs", params={"biz_no": check["check_no"]}, headers=h)
    ).json()["total"] == 1
    assert (
        await client.get(
            f"{BASE}/logs",
            params={"start_date": BIZ_DATE.isoformat(), "end_date": BIZ_DATE.isoformat()},
            headers=h,
        )
    ).json()["total"] == 2

    # 列表可按单号检索
    listed = (await client.get(f"{BASE}/checks", params={"keyword": check["check_no"]}, headers=h)).json()
    assert listed["total"] == 1 and listed["items"][0]["id"] == check["id"]


async def test_check_diff_survives_movement(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    await _seed_stock(db, warehouse_id, sku_id, "10")

    # 草稿：账面 10，实盘未填
    r = await client.post(f"{BASE}/checks", json=_check([{"sku_id": sku_id}]), headers=h)
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["items"][0]["actual_qty"] is None and draft["items"][0]["diff_qty"] == 0.0

    # 草稿到审核之间卖出 2 个：库存 8
    await _seed_stock(db, warehouse_id, sku_id, "-2", biz_type="销售出库", biz_no="XS202612110001")

    # 实盘 8：book_qty 保留生成时的快照 10，diff = -2
    r = await client.put(
        f"{BASE}/checks/{draft['id']}",
        json=_check([{"sku_id": sku_id, "actual_qty": "8"}]),
        headers=h,
    )
    assert r.status_code == 200, r.text
    item = r.json()["items"][0]
    assert (item["book_qty"], item["actual_qty"], item["diff_qty"]) == (10.0, 8.0, -2.0)

    assert (await client.post(f"{BASE}/checks/{draft['id']}/audit", headers=h)).status_code == 200

    # 相对调整：8 + (-2) = 6，保住期间的真实出库
    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("6")
    log = (await _logs(db, sku_id))[-1]
    assert (log.biz_type, log.change_qty, log.before_qty, log.after_qty) == (
        "盘亏",
        Decimal("-2"),
        Decimal("8"),
        Decimal("6"),
    )


async def test_initial_check_only_once(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, _category_id, sku_id = await _fixtures(db)

    r = await client.post(
        f"{BASE}/checks",
        json=_check([{"sku_id": sku_id, "actual_qty": "12"}], check_type=1),
        headers=h,
    )
    assert r.status_code == 201, r.text
    check = r.json()
    assert check["check_type"] == 1 and check["items"][0]["book_qty"] == 0.0

    assert (await client.post(f"{BASE}/checks/{check['id']}/audit", headers=h)).status_code == 200

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("12")
    logs = await _logs(db, sku_id)
    assert len(logs) == 1
    assert (logs[0].biz_type, logs[0].biz_no) == ("期初建账", check["check_no"])
    assert (logs[0].change_qty, logs[0].before_qty, logs[0].after_qty) == (
        Decimal("12"),
        Decimal("0"),
        Decimal("12"),
    )

    # 已审核的期初盘点只允许一张
    r = await client.post(
        f"{BASE}/checks",
        json=_check([{"sku_id": sku_id, "actual_qty": "12"}], check_type=1),
        headers=h,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "已存在期初盘点单，不能再次期初建账"


async def test_initial_check_rejected_after_flow(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    await _seed_stock(db, warehouse_id, sku_id, "5")

    r = await client.post(
        f"{BASE}/checks",
        json=_check([{"sku_id": sku_id, "actual_qty": "5"}], check_type=1),
        headers=h,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "已存在进销流水，不能再次期初建账"


async def test_stock_list_filters_below_lower(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, category_id, sku_id = await _fixtures(db)

    product = await make_product(db, code="P002", name="牵引绳", category_id=category_id)
    plenty = await make_sku(
        db, product, code="S002", spec="2 米", purchase_unit=None, purchase_ratio="1",
        stock_lower="5",
    )
    empty = await make_sku(
        db, product, code="S003", spec="3 米", purchase_unit=None, purchase_ratio="1",
        stock_lower="3",
    )
    below = await make_sku(
        db, product, code="S004", spec="4 米", purchase_unit=None, purchase_ratio="1",
        stock_lower="5",
    )
    stopped = await make_sku(
        db, product, code="S005", spec="停用款", purchase_unit=None, purchase_ratio="1",
        stock_lower="5", status=0,
    )

    await _seed_stock(db, warehouse_id, sku_id, "2")
    await _seed_stock(db, warehouse_id, plenty.id, "100", biz_no="CG202612110002")
    await _seed_stock(db, warehouse_id, below.id, "2", biz_no="CG202612110003")
    assert stopped.id and empty.id

    r = await client.get(f"{BASE}", headers=h)
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["total"] == 4  # 停用规格不出现；无库存行的规格按 0 出现
    assert set(page["items"][0]) == {
        "sku_id",
        "product_name",
        "sku_code",
        "spec",
        "unit",
        "qty",
        "stock_lower",
    }
    by_sku = {row["sku_id"]: row for row in page["items"]}
    assert by_sku[sku_id]["qty"] == 2.0 and by_sku[sku_id]["stock_lower"] == 0.0
    assert by_sku[empty.id]["qty"] == 0.0 and by_sku[empty.id]["stock_lower"] == 3.0
    assert by_sku[plenty.id]["qty"] == 100.0

    r = await client.get(f"{BASE}", params={"below_lower": 1}, headers=h)
    assert r.status_code == 200, r.text
    page = r.json()
    assert page["total"] == 2
    assert {row["sku_id"] for row in page["items"]} == {empty.id, below.id}

    r = await client.get(f"{BASE}", params={"keyword": "牵引"}, headers=h)
    assert {row["sku_id"] for row in r.json()["items"]} == {
        plenty.id,
        empty.id,
        below.id,
    }
    r = await client.get(f"{BASE}", params={"category_id": category_id}, headers=h)
    assert r.json()["total"] == 4


async def test_check_scope_generates_items(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, category_id, sku_id = await _fixtures(db, stock_lower="5")

    product = await make_product(db, code="P002", name="牵引绳", category_id=category_id)
    enough = await make_sku(
        db, product, code="S002", spec="2 米", purchase_unit=None, purchase_ratio="1",
        stock_lower="5",
    )
    await _seed_stock(db, warehouse_id, sku_id, "1")
    await _seed_stock(db, warehouse_id, enough.id, "10", biz_no="CG202612110002")

    r = await client.post(
        f"{BASE}/checks",
        json=_check([], scope={"category_id": category_id, "only_below_lower": True}),
        headers=h,
    )
    assert r.status_code == 201, r.text
    check = r.json()
    assert len(check["items"]) == 1
    item = check["items"][0]
    assert item["sku_id"] == sku_id and item["book_qty"] == 1.0
    assert item["actual_qty"] is None and item["diff_qty"] == 0.0

    # 实盘 3 → 盘盈 2
    r = await client.put(
        f"{BASE}/checks/{check['id']}",
        json=_check([{"sku_id": sku_id, "actual_qty": "3"}]),
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert (await client.post(f"{BASE}/checks/{check['id']}/audit", headers=h)).status_code == 200

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("3")
    log = (await _logs(db, sku_id))[-1]
    assert (log.biz_type, log.change_qty, log.before_qty, log.after_qty) == (
        "盘盈",
        Decimal("2"),
        Decimal("1"),
        Decimal("3"),
    )


async def test_audit_requires_actual_qty(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    await _seed_stock(db, warehouse_id, sku_id, "10")

    r = await client.post(f"{BASE}/checks", json=_check([{"sku_id": sku_id}]), headers=h)
    assert r.status_code == 201, r.text
    check = r.json()

    r = await client.post(f"{BASE}/checks/{check['id']}/audit", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "第 1 行未填写实盘数量"

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("10")
    assert len(await _logs(db, sku_id)) == 1
    r = await client.get(f"{BASE}/checks/{check['id']}", headers=h)
    assert r.status_code == 200 and r.json()["status"] == 0


async def test_draft_check_edit_and_delete(client: AsyncClient, db: AsyncSession) -> None:
    h, _admin_user = await _admin(db, client)
    warehouse_id, _category_id, sku_id = await _fixtures(db)
    await _seed_stock(db, warehouse_id, sku_id, "10")

    r = await client.post(
        f"{BASE}/checks",
        json=_check([{"sku_id": sku_id, "actual_qty": "10"}], remark="盘一遍"),
        headers=h,
    )
    assert r.status_code == 201, r.text
    draft = r.json()
    assert draft["remark"] == "盘一遍"

    r = await client.put(
        f"{BASE}/checks/{draft['id']}",
        json=_check([{"sku_id": sku_id, "actual_qty": "7"}], remark="改过"),
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert r.json()["remark"] == "改过"
    assert r.json()["check_no"] == draft["check_no"]
    assert r.json()["items"][0]["diff_qty"] == -3.0

    assert (await client.delete(f"{BASE}/checks/{draft['id']}", headers=h)).status_code == 204
    assert (await client.get(f"{BASE}/checks/{draft['id']}", headers=h)).status_code == 404

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("10")
    assert len(await _logs(db, sku_id)) == 1

    # 已审核：不可改、不可删
    r = await client.post(
        f"{BASE}/checks", json=_check([{"sku_id": sku_id, "actual_qty": "9"}]), headers=h
    )
    audited_id = r.json()["id"]
    assert (await client.post(f"{BASE}/checks/{audited_id}/audit", headers=h)).status_code == 200

    r = await client.put(
        f"{BASE}/checks/{audited_id}",
        json=_check([{"sku_id": sku_id, "actual_qty": "8"}]),
        headers=h,
    )
    assert r.status_code == 400 and r.json()["detail"] == "单据已审核，不可修改"
    r = await client.delete(f"{BASE}/checks/{audited_id}", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "单据已审核，不可删除"

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("9")
    assert len(await _logs(db, sku_id)) == 2


async def test_second_initial_check_rejected_at_audit(
    client: AsyncClient, db: AsyncSession
) -> None:
    """两张期初草稿都能建，但第二张审核时必须被拦下。"""
    h, _admin_user = await _admin(db, client)
    warehouse_id, _category_id, sku_id = await _fixtures(db)

    r = await client.post(
        f"{BASE}/checks",
        json=_check([{"sku_id": sku_id, "actual_qty": "10"}], check_type=1),
        headers=h,
    )
    assert r.status_code == 201, r.text
    first = r.json()
    r = await client.post(
        f"{BASE}/checks",
        json=_check([{"sku_id": sku_id, "actual_qty": "20"}], check_type=1),
        headers=h,
    )
    assert r.status_code == 201, r.text
    second = r.json()

    assert (await client.post(f"{BASE}/checks/{first['id']}/audit", headers=h)).status_code == 200

    r = await client.post(f"{BASE}/checks/{second['id']}/audit", headers=h)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "已存在期初建账单据"

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("10")
    logs = await _logs(db, sku_id)
    assert len(logs) == 1
    assert (logs[0].biz_type, logs[0].biz_no) == ("期初建账", first["check_no"])
    r = await client.get(f"{BASE}/checks/{second['id']}", headers=h)
    assert r.status_code == 200 and r.json()["status"] == 0  # 失败审核已回滚为草稿


async def test_initial_check_rejected_at_audit_after_flow(
    client: AsyncClient, db: AsyncSession
) -> None:
    """期初草稿创建后发生进销流水，审核时必须被拦下且库存不变。"""
    h, _admin_user = await _admin(db, client)
    warehouse_id, _category_id, sku_id = await _fixtures(db)

    r = await client.post(
        f"{BASE}/checks",
        json=_check([{"sku_id": sku_id, "actual_qty": "10"}], check_type=1),
        headers=h,
    )
    assert r.status_code == 201, r.text
    draft = r.json()

    await _seed_stock(db, warehouse_id, sku_id, "5")

    r = await client.post(f"{BASE}/checks/{draft['id']}/audit", headers=h)
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "已存在进销流水，不能再次期初建账"

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("5")
    assert [log.biz_type for log in await _logs(db, sku_id)] == ["采购入库"]
    r = await client.get(f"{BASE}/checks/{draft['id']}", headers=h)
    assert r.json()["status"] == 0


async def test_update_check_updates_rows_in_place(
    client: AsyncClient, db: AsyncSession
) -> None:
    """PUT 只按 sku_id 就地回填实盘数，未提交的明细保持原值。"""
    h, _admin_user = await _admin(db, client)
    warehouse_id, category_id, sku_id = await _fixtures(db)
    product = await make_product(db, code="P002", name="牵引绳", category_id=category_id)
    other = await make_sku(
        db, product, code="S002", spec="2 米", purchase_unit=None, purchase_ratio="1"
    )
    await _seed_stock(db, warehouse_id, sku_id, "10")
    await _seed_stock(db, warehouse_id, other.id, "4", biz_no="CG202612110002")

    r = await client.post(
        f"{BASE}/checks",
        json=_check([{"sku_id": sku_id}, {"sku_id": other.id}]),
        headers=h,
    )
    assert r.status_code == 201, r.text
    draft = r.json()
    assert [item["actual_qty"] for item in draft["items"]] == [None, None]

    r = await client.put(
        f"{BASE}/checks/{draft['id']}",
        json=_check([{"sku_id": other.id, "actual_qty": "6"}]),
        headers=h,
    )
    assert r.status_code == 200, r.text
    by_sku = {item["sku_id"]: item for item in r.json()["items"]}
    assert len(by_sku) == 2
    assert (by_sku[sku_id]["actual_qty"], by_sku[sku_id]["diff_qty"]) == (None, 0.0)
    assert (
        by_sku[other.id]["book_qty"],
        by_sku[other.id]["actual_qty"],
        by_sku[other.id]["diff_qty"],
    ) == (4.0, 6.0, 2.0)

    # 明细里没有的规格 → 400，且不改动任何行
    r = await client.put(
        f"{BASE}/checks/{draft['id']}",
        json=_check([{"sku_id": other.id, "actual_qty": "1"}, {"sku_id": 99999, "actual_qty": "1"}]),
        headers=h,
    )
    assert r.status_code == 400, r.text
    assert r.json()["detail"] == "规格不在盘点明细中：99999"

    r = await client.get(f"{BASE}/checks/{draft['id']}", headers=h)
    assert r.json()["items"][1]["actual_qty"] == 6.0  # 失败提交整体回滚

    await db.rollback()
    assert await _qty(db, warehouse_id, sku_id) == Decimal("10")
    assert await _qty(db, warehouse_id, other.id) == Decimal("4")
