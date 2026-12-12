from sqlalchemy import func, select

from app.models import Menu, Warehouse
from app.scripts.seed import seed_menus
from app.scripts.seeds import business
from app.scripts.seeds.business import seed_default_warehouse

COMPONENTS = {
    "base/product", "base/supplier", "base/customer", "base/warehouse", "base/category",
    "purchase/order", "purchase/return",
    "sales/order", "sales/return",
    "stock/stock", "stock/log", "stock/check",
    "report/inout", "report/sales",
}

PERMS = {
    "base:product:list", "base:product:add", "base:product:edit", "base:product:status",
    "base:category:list", "base:category:add", "base:category:edit", "base:category:delete",
    "base:supplier:list", "base:supplier:add", "base:supplier:edit", "base:supplier:delete",
    "base:customer:list", "base:customer:add", "base:customer:edit", "base:customer:delete",
    "base:warehouse:list", "base:warehouse:add", "base:warehouse:edit",
    "purchase:order:list", "purchase:order:add", "purchase:order:edit", "purchase:order:audit",
    "purchase:return:list", "purchase:return:add", "purchase:return:edit", "purchase:return:audit",
    "sales:order:list", "sales:order:add", "sales:order:edit", "sales:order:audit",
    "sales:return:list", "sales:return:add", "sales:return:edit", "sales:return:audit",
    "stock:stock:list", "stock:log:list",
    "stock:check:list", "stock:check:add", "stock:check:edit", "stock:check:audit",
    "report:inout:list", "report:sales:list",
}


async def test_business_seed_creates_menus(db) -> None:
    n = await seed_menus(db, business.MENUS)
    await db.commit()
    assert n > 0
    perms = {p for (p,) in (await db.execute(select(Menu.perm).where(Menu.perm.is_not(None)))).all()}
    assert {"base:product:list", "purchase:order:audit", "sales:order:audit", "stock:check:audit", "report:inout:list"} <= perms
    assert perms == PERMS
    # 再跑一次 n == 0（幂等）
    assert await seed_menus(db, business.MENUS) == 0


async def test_business_seed_tree_shape(db) -> None:
    await seed_menus(db, business.MENUS)
    await db.commit()
    dirs = (await db.execute(select(Menu).where(Menu.type == "D"))).scalars().all()
    assert {d.name for d in dirs} == {"基础资料", "采购管理", "销售管理", "库存管理", "报表中心"}
    pages = (await db.execute(select(Menu).where(Menu.type == "M"))).scalars().all()
    assert {p.component for p in pages} == COMPONENTS
    assert all(p.path == f"/{p.component}" for p in pages)
    buttons = (await db.execute(select(Menu).where(Menu.type == "B"))).scalars().all()
    assert len(buttons) == len(PERMS) - len(COMPONENTS)
    assert all(b.is_builtin for b in buttons)


async def test_default_warehouse_idempotent(db) -> None:
    assert await seed_default_warehouse(db) is True
    await db.commit()
    assert await seed_default_warehouse(db) is False
    assert (await db.execute(select(func.count()).select_from(Warehouse))).scalar_one() == 1
    wh = (await db.execute(select(Warehouse))).scalar_one()
    assert (wh.name, wh.is_default, wh.status) == ("主仓库", 1, 1)
