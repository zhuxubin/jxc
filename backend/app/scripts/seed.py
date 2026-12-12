import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.security import hash_password
from app.models import Menu, User
from app.scripts.seeds import ALL_SEEDS
from app.scripts.seeds.base import SeedNode
from app.scripts.seeds.business import seed_default_warehouse


class SeedError(Exception):
    pass


async def seed_menus(db: AsyncSession, nodes: list[SeedNode]) -> int:
    """Insert missing menu nodes (matched by seed_key); existing rows are left untouched.

    Flushes but does not commit; the caller commits. Returns the number of new rows.
    """
    rows = await db.execute(select(Menu.seed_key, Menu.id).where(Menu.seed_key.is_not(None)))
    existing: dict[str, int] = {k: i for k, i in rows.all()}
    return await _seed_level(db, nodes, 0, existing)


async def _seed_level(db: AsyncSession, nodes: list[SeedNode], parent_id: int, existing: dict[str, int]) -> int:
    created = 0
    for node in nodes:
        node_id = existing.get(node.key)
        if node_id is None:
            if node.perm:
                clash = (await db.execute(select(Menu.id).where(Menu.perm == node.perm))).first()
                if clash:
                    raise SeedError(
                        f"种子节点 {node.key} 的权限码 {node.perm} 已被其他菜单（id={clash[0]}）占用，"
                        "请在菜单管理中修改或删除该权限码后重试"
                    )
            menu = Menu(
                parent_id=parent_id,
                type=node.type,
                name=node.name,
                perm=node.perm,
                path=node.path,
                component=node.component,
                icon=node.icon,
                sort=node.sort,
                seed_key=node.key,
                is_builtin=True,
            )
            db.add(menu)
            await db.flush()
            node_id = menu.id
            existing[node.key] = node_id
            created += 1
        created += await _seed_level(db, node.children, node_id, existing)
    return created


async def seed_admin(db: AsyncSession) -> bool:
    """Create the admin user if missing. Flushes only; returns True if created."""
    found = (await db.execute(select(User.id).where(User.username == "admin"))).first()
    if found:
        return False
    db.add(
        User(
            username="admin",
            password_hash=hash_password(get_settings().ADMIN_INITIAL_PASSWORD),
            nickname="超级管理员",
            is_superuser=True,
        )
    )
    await db.flush()
    return True


async def _run(db: AsyncSession) -> tuple[bool, int]:
    admin_created = await seed_admin(db)
    created = 0
    for nodes in ALL_SEEDS:
        created += await seed_menus(db, nodes)
    await seed_default_warehouse(db)
    await db.commit()
    return admin_created, created


async def run_seed(db: AsyncSession) -> None:
    await _run(db)


async def _main() -> None:
    from app.core.db import SessionLocal, engine

    try:
        async with SessionLocal() as db:
            try:
                admin_created, created = await _run(db)
            except SeedError:
                await db.rollback()
                raise
        print(f"初始化完成：新增菜单 {created} 个，管理员{'已创建' if admin_created else '已存在'}")
    finally:
        await engine.dispose()


def main() -> None:
    try:
        asyncio.run(_main())
    except SeedError as e:
        print(f"种子初始化失败：{e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
