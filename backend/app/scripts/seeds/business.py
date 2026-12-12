from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Warehouse
from app.scripts.seeds.base import SeedNode


def _buttons(prefix: str, perm_prefix: str, items: list[tuple[str, str]]) -> list[SeedNode]:
    return [
        SeedNode(f"{prefix}.{k}", "B", name, perm=f"{perm_prefix}:{k}", sort=i)
        for i, (k, name) in enumerate(items, start=1)
    ]


def _page(
    key: str, name: str, component: str, perm: str, icon: str, sort: int,
    actions: list[tuple[str, str]] | None = None,
) -> SeedNode:
    return SeedNode(
        key, "M", name, perm=perm, path=f"/{component}", component=component, icon=icon, sort=sort,
        children=_buttons(key, perm.rsplit(":", 1)[0], actions or []),
    )


MENUS: list[SeedNode] = [
    SeedNode(
        "base", "D", "基础资料", path="/base", icon="AppstoreOutlined", sort=10,
        children=[
            _page(
                "base.product", "商品管理", "base/product", "base:product:list", "AppstoreOutlined", 1,
                [("add", "新增"), ("edit", "编辑"), ("status", "启用停用")],
            ),
            _page(
                "base.supplier", "供应商管理", "base/supplier", "base:supplier:list", "AppstoreOutlined", 2,
                [("add", "新增"), ("edit", "编辑"), ("delete", "删除")],
            ),
            _page(
                "base.customer", "客户管理", "base/customer", "base:customer:list", "AppstoreOutlined", 3,
                [("add", "新增"), ("edit", "编辑"), ("delete", "删除")],
            ),
            _page(
                "base.warehouse", "仓库管理", "base/warehouse", "base:warehouse:list", "AppstoreOutlined", 4,
                [("add", "新增"), ("edit", "编辑")],
            ),
            _page(
                "base.category", "商品分类", "base/category", "base:category:list", "AppstoreOutlined", 5,
                [("add", "新增"), ("edit", "编辑"), ("delete", "删除")],
            ),
        ],
    ),
    SeedNode(
        "purchase", "D", "采购管理", path="/purchase", icon="ShoppingCartOutlined", sort=20,
        children=[
            _page(
                "purchase.order", "采购订单", "purchase/order", "purchase:order:list", "ShoppingCartOutlined", 1,
                [("add", "新增"), ("edit", "编辑"), ("audit", "审核")],
            ),
            _page(
                "purchase.return", "采购退货", "purchase/return", "purchase:return:list", "ShoppingCartOutlined", 2,
                [("add", "新增"), ("edit", "编辑"), ("audit", "审核")],
            ),
        ],
    ),
    SeedNode(
        "sales", "D", "销售管理", path="/sales", icon="InboxOutlined", sort=30,
        children=[
            _page(
                "sales.order", "销售订单", "sales/order", "sales:order:list", "InboxOutlined", 1,
                [("add", "新增"), ("edit", "编辑"), ("audit", "审核")],
            ),
            _page(
                "sales.return", "销售退货", "sales/return", "sales:return:list", "InboxOutlined", 2,
                [("add", "新增"), ("edit", "编辑"), ("audit", "审核")],
            ),
        ],
    ),
    SeedNode(
        "stock", "D", "库存管理", path="/stock", icon="DatabaseOutlined", sort=40,
        children=[
            _page("stock.stock", "即时库存", "stock/stock", "stock:stock:list", "DatabaseOutlined", 1),
            _page("stock.log", "库存流水", "stock/log", "stock:log:list", "DatabaseOutlined", 2),
            _page(
                "stock.check", "库存盘点", "stock/check", "stock:check:list", "DatabaseOutlined", 3,
                [("add", "新增"), ("edit", "编辑"), ("audit", "审核")],
            ),
        ],
    ),
    SeedNode(
        "report", "D", "报表中心", path="/report", icon="FileTextOutlined", sort=50,
        children=[
            _page("report.inout", "进销存报表", "report/inout", "report:inout:list", "FileTextOutlined", 1),
            _page("report.sales", "销售统计", "report/sales", "report:sales:list", "FileTextOutlined", 2),
        ],
    ),
]


async def seed_default_warehouse(db: AsyncSession) -> bool:
    """Create the default warehouse「主仓库」when no warehouse exists.

    Flushes but does not commit; the caller commits. Returns True if created.
    """
    found = (await db.execute(select(Warehouse.id).limit(1))).first()
    if found:
        return False
    db.add(Warehouse(name="主仓库", code="MAIN", is_default=1, status=1))
    await db.flush()
    return True
