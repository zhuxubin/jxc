from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import (
    login,
    make_category,
    make_customer,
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


async def test_category_tree_and_delete_guard(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    parent = await make_category(db, "宠物用品", sort=2)
    child = await make_category(db, "航空箱", parent_id=parent.id, sort=1)
    other = await make_category(db, "其他", sort=1)

    r = await client.get(f"{BASE}/categories", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert [c["name"] for c in body] == ["其他", "宠物用品"]
    assert [c["name"] for c in body[1]["children"]] == ["航空箱"]
    assert body[0]["children"] == []

    r = await client.delete(f"{BASE}/categories/{parent.id}", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "该分类下还有子分类"

    await make_product(db, code="P001", category_id=other.id)
    r = await client.delete(f"{BASE}/categories/{other.id}", headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "该分类下还有商品"

    assert (await client.delete(f"{BASE}/categories/{child.id}", headers=h)).status_code == 204


async def test_category_create_and_update(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    r = await client.post(f"{BASE}/categories", json={"name": "猫粮", "sort": 3}, headers=h)
    assert r.status_code == 201
    created = r.json()
    assert created["parent_id"] == 0 and created["status"] == 1 and created["children"] == []

    r = await client.put(
        f"{BASE}/categories/{created['id']}", json={"name": "狗粮", "parent_id": 0, "sort": 1}, headers=h
    )
    assert r.status_code == 200 and r.json()["name"] == "狗粮"

    r = await client.post(f"{BASE}/categories", json={"name": "x", "parent_id": 9999}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "上级分类不存在"
    r = await client.post(f"{BASE}/categories", json={"name": "x", "unknown": 1}, headers=h)
    assert r.status_code == 422
    r = await client.put(f"{BASE}/categories/9999", json={"name": "x"}, headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "分类不存在"


async def test_category_parent_cycle_rejected(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    parent = await make_category(db, "宠物用品")
    child = await make_category(db, "航空箱", parent_id=parent.id)

    r = await client.put(
        f"{BASE}/categories/{parent.id}", json={"name": "宠物用品", "parent_id": child.id}, headers=h
    )
    assert r.status_code == 400 and r.json()["detail"] == "上级分类不能是自身或其下级"

    r = await client.put(
        f"{BASE}/categories/{parent.id}", json={"name": "宠物用品", "parent_id": parent.id}, headers=h
    )
    assert r.status_code == 400 and r.json()["detail"] == "上级分类不能是自身或其下级"

    r = await client.get(f"{BASE}/categories", headers=h)
    assert [c["name"] for c in r.json()] == ["宠物用品"]
    assert [c["name"] for c in r.json()[0]["children"]] == ["航空箱"]


async def test_warehouse_single_only(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    wh = await make_warehouse(db)

    r = await client.post(f"{BASE}/warehouses", json={"name": "二号仓", "code": "WH2"}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "当前版本仅支持单仓库"

    wh.status = 0
    await db.commit()
    r = await client.post(
        f"{BASE}/warehouses", json={"name": "二号仓", "code": "WH2", "is_default": 1}, headers=h
    )
    assert r.status_code == 201
    created = r.json()
    assert created["name"] == "二号仓" and created["code"] == "WH2" and created["is_default"] == 1

    r = await client.put(f"{BASE}/warehouses/{created['id']}", json={"name": "二号仓", "code": "WH22"}, headers=h)
    assert r.status_code == 200 and r.json()["code"] == "WH22"

    r = await client.get(f"{BASE}/warehouses", headers=h)
    assert r.status_code == 200
    rows = {w["name"]: w for w in r.json()}
    assert set(rows) == {"主仓库", "二号仓"}
    assert rows["主仓库"]["is_default"] == 0  # 默认仓唯一，切到新仓

    # 只改名称而省略 status（默认 1）也不能悄悄启用第二个仓库
    r = await client.put(f"{BASE}/warehouses/{wh.id}", json={"name": "主仓库", "code": "主仓库"}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "当前版本仅支持单仓库"
    r = await client.put(
        f"{BASE}/warehouses/{wh.id}", json={"name": "主仓库", "code": "主仓库", "status": 1}, headers=h
    )
    assert r.status_code == 400 and r.json()["detail"] == "当前版本仅支持单仓库"

    r = await client.put(f"{BASE}/warehouses/9999", json={"name": "x", "code": "X"}, headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "仓库不存在"


async def test_supplier_crud_and_perm(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    await make_user_with_perms(db, "viewer", ["base:supplier:list"])
    vh = await login(client, "viewer")

    r = await client.post(f"{BASE}/suppliers", json={"name": "杭州宠物"}, headers=vh)
    assert r.status_code == 403
    assert (await client.get(f"{BASE}/suppliers", headers=vh)).status_code == 200
    assert (await client.get(f"{BASE}/suppliers")).status_code == 401

    r = await client.post(
        f"{BASE}/suppliers",
        json={"name": "杭州宠物", "contact": "张三", "phone": "13800000000"},
        headers=h,
    )
    assert r.status_code == 201
    sid = r.json()["id"]

    r = await client.post(f"{BASE}/suppliers", json={"name": "杭州宠物"}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "供应商名称已存在"

    r = await client.get(f"{BASE}/suppliers", params={"name": "杭州"}, headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1 and body["items"][0]["contact"] == "张三"

    r = await client.put(f"{BASE}/suppliers/{sid}", json={"name": "杭州宠物用品", "status": 0}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "杭州宠物用品" and r.json()["status"] == 0

    assert (await client.delete(f"{BASE}/suppliers/{sid}", headers=h)).status_code == 204
    r = await client.delete(f"{BASE}/suppliers/{sid}", headers=h)
    assert r.status_code == 404 and r.json()["detail"] == "供应商不存在"


async def test_supplier_delete_blocked_by_document(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    await make_warehouse(db)
    supplier = await make_supplier(db, "杭州宠物")
    cat = await make_category(db)
    product = await make_product(db, code="P001", name="航空笼", category_id=cat.id)
    sku = await make_sku(
        db, product, code="S001", spec="60cm", purchase_unit=None, purchase_ratio="1"
    )

    r = await client.post(
        "/api/purchase/orders",
        json={
            "supplier_id": supplier.id,
            "order_date": "2026-12-11",
            "items": [{"sku_id": sku.id, "qty": 2, "unit_price": 30}],
        },
        headers=h,
    )
    assert r.status_code == 201, r.text
    order_id = r.json()["id"]
    assert (await client.post(f"/api/purchase/orders/{order_id}/audit", headers=h)).status_code == 200

    # 已被审核采购单引用 → 400，且供应商仍在
    r = await client.delete(f"{BASE}/suppliers/{supplier.id}", headers=h)
    assert r.status_code == 400
    assert r.json()["detail"] == "该供应商已被单据引用，请改为停用"
    r = await client.get(f"{BASE}/suppliers", headers=h)
    assert [s["id"] for s in r.json()["items"]] == [supplier.id]


async def test_customer_crud(client: AsyncClient, db: AsyncSession) -> None:
    h = await _admin(db, client)
    await make_customer(db, "老客户")

    r = await client.post(f"{BASE}/customers", json={"name": "老客户"}, headers=h)
    assert r.status_code == 400 and r.json()["detail"] == "客户名称已存在"

    r = await client.post(f"{BASE}/customers", json={"name": "新客户", "phone": "139"}, headers=h)
    assert r.status_code == 201
    cid = r.json()["id"]
    r = await client.get(f"{BASE}/customers", headers=h)
    assert r.json()["total"] == 2
    r = await client.put(f"{BASE}/customers/{cid}", json={"name": "新客户2", "phone": None}, headers=h)
    assert r.status_code == 200 and r.json()["name"] == "新客户2" and r.json()["phone"] is None
    assert (await client.delete(f"{BASE}/customers/{cid}", headers=h)).status_code == 204


async def test_options_require_login_only(client: AsyncClient, db: AsyncSession) -> None:
    parent = await make_category(db, "宠物用品", sort=1)
    await make_category(db, "停用分类", status=0)
    await make_supplier(db, "供应商A")
    await make_supplier(db, "停用供应商", status=0)
    await make_customer(db, "客户A")
    await make_warehouse(db)

    await make_user(db, "plain")
    h = await login(client, "plain")

    for path in ("categories", "suppliers", "customers", "warehouses"):
        r = await client.get(f"{BASE}/options/{path}", headers=h)
        assert r.status_code == 200, path
        assert isinstance(r.json(), list)
        if r.json():
            assert set(r.json()[0]) == {"id", "name"}

    r = await client.get(f"{BASE}/options/categories", headers=h)
    assert [c["name"] for c in r.json()] == [parent.name]
    r = await client.get(f"{BASE}/options/suppliers", headers=h)
    assert [s["name"] for s in r.json()] == ["供应商A"]

    assert (await client.get(f"{BASE}/options/suppliers")).status_code == 401
