from datetime import date
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Sku, Stock, StockLog
from tests.factories import (
    login,
    make_category,
    make_product,
    make_sku,
    make_supplier,
    make_user,
    make_user_with_perms,
    make_warehouse,
)

BASE = "/api/base"


async def _admin(db: AsyncSession, client: AsyncClient) -> dict[str, str]:
    await make_user(db, "admin", superuser=True)
    return await login(client, "admin")


def _sku(code: str, spec: str, **over: object) -> dict[str, object]:
    body: dict[str, object] = {"code": code, "spec": spec}
    body.update(over)
    return body


def _product(code: str, name: str, category_id: int, skus: list[dict[str, object]], **over: object) -> dict:
    body: dict[str, object] = {"code": code, "name": name, "category_id": category_id, "skus": skus}
    body.update(over)
    return body


async def test_create_product_with_skus(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    cat = await make_category(db, "宠物用品")
    payload = _product(
        "P001",
        "航空笼",
        cat.id,
        [
            _sku(
                "S001",
                "60×45×50cm 灰色",
                barcode="690123",
                purchase_unit="箱",
                purchase_ratio=6,
                purchase_price=120,
                retail_price=35,
                stock_lower=2,
            ),
            _sku("S002", "80×60×60cm 米白", retail_price=68),
        ],
        brand="宠安",
        unit="个",
        remark="常用款",
    )

    r = await client.post(f"{BASE}/products", json=payload, headers=h)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["code"] == "P001" and body["name"] == "航空笼"
    assert body["status"] == 1 and body["unit"] == "个" and body["brand"] == "宠安"
    skus = body["skus"]
    assert [s["code"] for s in skus] == ["S001", "S002"]
    assert [s["id"] for s in skus] == sorted(s["id"] for s in skus)  # 按 id 升序
    assert skus[0]["purchase_unit"] == "箱"
    assert skus[0]["purchase_ratio"] == 6.0
    assert skus[0]["purchase_price"] == 120.0 and skus[0]["retail_price"] == 35.0
    assert skus[0]["stock_lower"] == 2.0 and skus[0]["barcode"] == "690123"
    assert skus[1]["purchase_unit"] is None and skus[1]["purchase_ratio"] == 1.0

    r = await client.get(f"{BASE}/products/{body['id']}", headers=h)
    assert r.status_code == 200
    detail = r.json()
    assert detail["category_id"] == cat.id and detail["remark"] == "常用款"
    assert [s["code"] for s in detail["skus"]] == ["S001", "S002"]

    r = await client.get(f"{BASE}/products", params={"keyword": "航空"}, headers=h)
    assert r.status_code == 200
    page = r.json()
    assert page["total"] == 1 and page["items"][0]["code"] == "P001"

    # 商品编码 / 规格编码唯一
    r = await client.post(f"{BASE}/products", json={**payload, "skus": [_sku("S003", "x")]}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "商品编码已存在"
    r = await client.post(f"{BASE}/products", json={**payload, "code": "P002"}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "规格编码已存在"

    # 至少一个规格；未知字段拒绝
    r = await client.post(f"{BASE}/products", json={**payload, "code": "P003", "skus": []}, headers=h)
    assert r.status_code == 422
    r = await client.post(
        f"{BASE}/products",
        json={**payload, "code": "P003", "skus": [_sku("S009", "x")], "unknown": 1},
        headers=h,
    )
    assert r.status_code == 422

    r = await client.get(f"{BASE}/products/9999", headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "商品不存在"


async def test_ratio_must_be_positive(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    cat = await make_category(db)
    base = {"code": "P001", "name": "航空笼", "category_id": cat.id}

    r = await client.post(
        f"{BASE}/products",
        json={**base, "skus": [_sku("S001", "60cm", purchase_unit="箱", purchase_ratio=0)]},
        headers=h,
    )
    assert r.status_code == 422
    r = await client.post(
        f"{BASE}/products",
        json={**base, "skus": [_sku("S001", "60cm", purchase_unit="箱", purchase_ratio=-3)]},
        headers=h,
    )
    assert r.status_code == 422

    # 不传采购单位 → ratio 强制为 1
    r = await client.post(
        f"{BASE}/products", json={**base, "skus": [_sku("S002", "60cm", purchase_ratio=6)]}, headers=h
    )
    assert r.status_code == 201, r.text
    sku = r.json()["skus"][0]
    assert sku["purchase_unit"] is None and sku["purchase_ratio"] == 1.0

    # 采购单位为空字符串同样视为无采购单位
    r = await client.post(
        f"{BASE}/products",
        json={**base, "code": "P002", "skus": [_sku("S003", "60cm", purchase_unit="", purchase_ratio="6")]},
        headers=h,
    )
    assert r.status_code == 201, r.text
    sku = r.json()["skus"][0]
    assert sku["purchase_unit"] is None and sku["purchase_ratio"] == 1.0


async def test_sku_removal_guard(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    wh = await make_warehouse(db)
    cat = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=cat.id)
    keep = await make_sku(db, product, code="S001", spec="60cm")
    stocked = await make_sku(db, product, code="S002", spec="80cm")
    db.add(Stock(warehouse_id=wh.id, sku_id=stocked.id, qty=Decimal("6")))
    await db.commit()

    # 有库存的规格从提交列表移除 → 400
    r = await client.put(
        f"{BASE}/products/{product.id}",
        json=_product("P001", "航空笼", cat.id, [_sku("S001", "60cm")]),
        headers=h,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "该规格已有库存、流水或单据引用，请改为停用"

    # 更新已有规格 + 新增规格
    r = await client.put(
        f"{BASE}/products/{product.id}",
        json=_product(
            "P001",
            "航空笼 大号",
            cat.id,
            [
                {**_sku("S001", "60cm 灰色", purchase_unit="箱", purchase_ratio=6), "id": keep.id},
                {**_sku("S002", "80cm", purchase_unit="箱", purchase_ratio=6, status=0), "id": stocked.id},
                _sku("S003", "100cm"),
            ],
            brand="宠安",
        ),
        headers=h,
    )
    assert r.status_code == 200, r.text
    updated = r.json()
    assert updated["name"] == "航空笼 大号" and updated["brand"] == "宠安"
    assert [s["code"] for s in updated["skus"]] == ["S001", "S002", "S003"]
    assert updated["skus"][0]["spec"] == "60cm 灰色"
    assert updated["skus"][1]["status"] == 0
    assert updated["skus"][0]["id"] == keep.id

    # 只有流水、现存量 0 的规格同样不可删除
    product2 = await make_product(db, code="P002", name="猫爬架", category_id=cat.id)
    logged = await make_sku(db, product2, code="S010", spec="小号")
    db.add(
        StockLog(
            warehouse_id=wh.id,
            sku_id=logged.id,
            biz_type="期初",
            biz_date=date(2026, 12, 11),
            change_qty=Decimal("1"),
            before_qty=Decimal("0"),
            after_qty=Decimal("1"),
            created_by=0,
        )
    )
    await db.commit()
    r = await client.put(
        f"{BASE}/products/{product2.id}",
        json=_product("P002", "猫爬架", cat.id, [_sku("S011", "大号")]),
        headers=h,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "该规格已有库存、流水或单据引用，请改为停用"

    # 无库存无流水的规格可以删除
    product3 = await make_product(db, code="P003", name="猫砂盆", category_id=cat.id)
    free = await make_sku(db, product3, code="S020", spec="小号")
    dropped = await make_sku(db, product3, code="S021", spec="中号")
    r = await client.put(
        f"{BASE}/products/{product3.id}",
        json=_product(
            "P003",
            "猫砂盆",
            cat.id,
            [{**_sku("S020", "小号 加深"), "id": free.id}, _sku("S022", "大号")],
        ),
        headers=h,
    )
    assert r.status_code == 200, r.text
    assert [s["code"] for s in r.json()["skus"]] == ["S020", "S022"]
    assert r.json()["skus"][0]["id"] == free.id
    assert (await db.execute(select(Sku.id).where(Sku.id == dropped.id))).first() is None

    # 提交了不属于该商品的规格 id → 400
    r = await client.put(
        f"{BASE}/products/{product3.id}",
        json=_product("P003", "猫砂盆", cat.id, [{**_sku("S020", "小号"), "id": keep.id}]),
        headers=h,
    )
    assert r.status_code == 400 and r.json()["detail"] == "规格不属于该商品"


async def test_search_only_enabled(client: AsyncClient, db: AsyncSession) -> None:
    cat = await make_category(db)
    on = await make_product(db, code="P001", name="航空笼", category_id=cat.id)
    await make_sku(db, on, code="S001", spec="60cm 灰色", retail_price="35")
    off_product = await make_product(db, code="P002", name="停用商品", category_id=cat.id, status=0)
    await make_sku(db, off_product, code="S002", spec="停用商品规格")
    on2 = await make_product(db, code="P003", name="猫爬架", category_id=cat.id)
    await make_sku(db, on2, code="S003", spec="小号", status=0)

    await make_user(db, "plain")
    h = await login(client, "plain")

    assert (await client.get(f"{BASE}/skus/search")).status_code == 401

    r = await client.get(f"{BASE}/skus/search", headers=h)
    assert r.status_code == 200, r.text
    rows = r.json()
    assert [row["code"] for row in rows] == ["S001"]
    assert set(rows[0]) == {
        "id",
        "product_name",
        "code",
        "spec",
        "retail_price",
        "purchase_unit",
        "purchase_ratio",
        "unit",
    }
    assert rows[0]["product_name"] == "航空笼" and rows[0]["unit"] == "个"
    assert rows[0]["retail_price"] == 35.0 and rows[0]["purchase_ratio"] == 6.0

    for keyword, expected in (("航空", ["S001"]), ("S001", ["S001"]), ("灰色", ["S001"]), ("猫爬", [])):
        r = await client.get(f"{BASE}/skus/search", params={"keyword": keyword}, headers=h)
        assert [row["code"] for row in r.json()] == expected, keyword

    # 上限 30 条
    bulk = await make_product(db, code="P004", name="批量商品", category_id=cat.id)
    for i in range(31):
        db.add(
            Sku(
                product_id=bulk.id,
                code=f"B{i:02d}",
                spec=f"规格{i}",
                purchase_unit=None,
                purchase_ratio=Decimal("1"),
                purchase_price=Decimal("0"),
                retail_price=Decimal("10"),
                stock_lower=Decimal("0"),
            )
        )
    await db.commit()
    r = await client.get(f"{BASE}/skus/search", params={"keyword": "批量"}, headers=h)
    assert len(r.json()) == 30


async def test_product_write_perms_split(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    cat = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=cat.id)
    sku = await make_sku(db, product, code="S001", spec="60cm")
    body = _product(
        "P001",
        "航空笼",
        cat.id,
        [{**_sku("S001", "60cm", retail_price="35"), "id": sku.id}],
    )

    # 只有状态权限：不能改商品，只能切状态
    await make_user_with_perms(db, "statuser", ["base:product:status"])
    sh = await login(client, "statuser")
    r = await client.put(f"{BASE}/products/{product.id}", json=body, headers=sh)
    assert r.status_code == 403

    r = await client.put(f"{BASE}/products/{product.id}/status", json={"status": 0}, headers=sh)
    assert r.status_code == 200, r.text
    changed = r.json()
    assert changed["status"] == 0 and changed["name"] == "航空笼"
    assert changed["skus"][0]["retail_price"] == 35.0

    r = await client.put(
        f"{BASE}/products/{product.id}/status", json={"status": 1, "name": "改名"}, headers=sh
    )
    assert r.status_code == 422
    r = await client.put(f"{BASE}/products/{product.id}/status", json={"status": 2}, headers=sh)
    assert r.status_code == 422
    r = await client.put(f"{BASE}/products/9999/status", json={"status": 1}, headers=sh)
    assert r.status_code == 404 and r.json()["detail"] == "商品不存在"

    # 只有编辑权限：能改商品，不能切状态
    await make_user_with_perms(db, "editor", ["base:product:edit"])
    eh = await login(client, "editor")
    r = await client.put(
        f"{BASE}/products/{product.id}",
        json={**body, "name": "航空笼 大号", "status": 1},
        headers=eh,
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "航空笼 大号" and r.json()["status"] == 1
    r = await client.put(f"{BASE}/products/{product.id}/status", json={"status": 0}, headers=eh)
    assert r.status_code == 403

    # 无任何商品权限：写接口一律 403
    await make_user(db, "nobody")
    nh = await login(client, "nobody")
    assert (await client.post(f"{BASE}/products", json=body, headers=nh)).status_code == 403
    assert (await client.put(f"{BASE}/products/{product.id}", json=body, headers=nh)).status_code == 403
    assert (
        await client.put(f"{BASE}/products/{product.id}/status", json={"status": 1}, headers=nh)
    ).status_code == 403
    assert (await client.get(f"{BASE}/products", headers=nh)).status_code == 403


async def test_sku_removal_guard_by_document_reference(
    client: AsyncClient, db: AsyncSession
) -> None:
    h = await _admin(db, client)
    await make_warehouse(db)
    cat = await make_category(db)
    supplier = await make_supplier(db, "杭州宠物")
    product = await make_product(db, code="P001", name="航空笼", category_id=cat.id)
    keep = await make_sku(db, product, code="S001", spec="60cm")
    referenced = await make_sku(
        db, product, code="S002", spec="80cm", purchase_unit=None, purchase_ratio="1"
    )

    r = await client.post(
        "/api/purchase/orders",
        json={
            "supplier_id": supplier.id,
            "order_date": "2026-12-11",
            "items": [{"sku_id": referenced.id, "qty": 1, "unit_price": 30}],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text

    # 草稿单据也引用该规格，从商品里删除 → 400，而不是触发 FK 报 500
    r = await client.put(
        f"{BASE}/products/{product.id}",
        json=_product("P001", "航空笼", cat.id, [{**_sku("S001", "60cm"), "id": keep.id}]),
        headers=h,
    )
    assert r.status_code == 400
    assert r.json()["detail"] == "该规格已有库存、流水或单据引用，请改为停用"
    assert (await db.execute(select(Sku.id).where(Sku.id == referenced.id))).first() is not None
