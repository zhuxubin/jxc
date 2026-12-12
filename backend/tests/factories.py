from decimal import Decimal

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models import (
    Category,
    Customer,
    Menu,
    Product,
    Role,
    Sku,
    Supplier,
    User,
    Warehouse,
)


async def make_user(
    db: AsyncSession,
    username: str,
    password: str = "pass123",
    *,
    superuser: bool = False,
    status: int = 1,
    roles: tuple[Role, ...] | list[Role] = (),
) -> User:
    user = User(
        username=username,
        password_hash=hash_password(password),
        nickname=username,
        status=status,
        is_superuser=superuser,
        roles=list(roles),
    )
    db.add(user)
    await db.commit()
    return user


async def login(client: httpx.AsyncClient, username: str, password: str = "pass123") -> dict[str, str]:
    r = await client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


async def make_menu(
    db: AsyncSession,
    type: str,
    name: str,
    *,
    parent_id: int = 0,
    perm: str | None = None,
    path: str | None = None,
    component: str | None = None,
    status: int = 1,
    sort: int = 0,
) -> Menu:
    menu = Menu(
        type=type, name=name, parent_id=parent_id, perm=perm, path=path,
        component=component, status=status, sort=sort,
    )
    db.add(menu)
    await db.commit()
    return menu


async def make_role(
    db: AsyncSession,
    code: str,
    *,
    menus: tuple[Menu, ...] | list[Menu] = (),
    status: int = 1,
) -> Role:
    role = Role(code=code, name=code, status=status, menus=list(menus))
    db.add(role)
    await db.commit()
    return role


async def make_supplier(
    db: AsyncSession,
    name: str = "默认供应商",
    *,
    contact: str | None = None,
    phone: str | None = None,
    status: int = 1,
) -> Supplier:
    supplier = Supplier(name=name, contact=contact, phone=phone, status=status)
    db.add(supplier)
    await db.commit()
    return supplier


async def make_customer(
    db: AsyncSession,
    name: str = "默认客户",
    *,
    phone: str | None = None,
    status: int = 1,
) -> Customer:
    customer = Customer(name=name, phone=phone, status=status)
    db.add(customer)
    await db.commit()
    return customer


async def make_warehouse(
    db: AsyncSession,
    name: str = "主仓库",
    *,
    code: str | None = None,
    is_default: int = 1,
    status: int = 1,
) -> Warehouse:
    warehouse = Warehouse(
        name=name, code=code or name, is_default=is_default, status=status
    )
    db.add(warehouse)
    await db.commit()
    return warehouse


async def make_category(
    db: AsyncSession,
    name: str = "默认分类",
    *,
    parent_id: int = 0,
    sort: int = 0,
    status: int = 1,
) -> Category:
    category = Category(name=name, parent_id=parent_id, sort=sort, status=status)
    db.add(category)
    await db.commit()
    return category


async def make_product(
    db: AsyncSession,
    code: str = "P001",
    name: str = "测试商品",
    *,
    category_id: int | None = None,
    brand: str | None = None,
    unit: str = "个",
    status: int = 1,
) -> Product:
    if category_id is None:
        category_id = (await make_category(db)).id
    product = Product(
        code=code, name=name, category_id=category_id, brand=brand, unit=unit, status=status
    )
    db.add(product)
    await db.commit()
    return product


async def make_sku(
    db: AsyncSession,
    product: Product,
    code: str | None = None,
    *,
    spec: str = "默认规格",
    barcode: str | None = None,
    purchase_unit: str | None = "箱",
    purchase_ratio: str = "6",
    purchase_price: str = "0",
    retail_price: str = "35",
    stock_lower: str = "0",
    status: int = 1,
) -> Sku:
    sku = Sku(
        product_id=product.id,
        code=code or f"S{product.id}",
        spec=spec,
        barcode=barcode,
        purchase_unit=purchase_unit,
        purchase_ratio=Decimal(purchase_ratio),
        purchase_price=Decimal(purchase_price),
        retail_price=Decimal(retail_price),
        stock_lower=Decimal(stock_lower),
        status=status,
    )
    db.add(sku)
    await db.commit()
    return sku


async def make_user_with_perms(db: AsyncSession, username: str, perms: list[str]) -> User:
    """Non-superuser holding exactly `perms` (via B-type menus, reused by perm if present)."""
    menus: list[Menu] = []
    for perm in perms:
        menu = (await db.execute(select(Menu).where(Menu.perm == perm))).scalar_one_or_none()
        if menu is None:
            menu = await make_menu(db, "B", perm, perm=perm)
        menus.append(menu)
    role = await make_role(db, f"role_{username}", menus=menus)
    return await make_user(db, username, roles=[role])
