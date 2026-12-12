from sqlalchemy import select

from app.models import Menu
from app.scripts.seed import seed_menus
from app.scripts.seeds import chat


async def test_chat_seed_creates_menu(db) -> None:
    n = await seed_menus(db, chat.MENUS)
    await db.commit()
    assert n == 1

    menu = (
        await db.execute(select(Menu).where(Menu.perm == "chat:chat:list"))
    ).scalar_one()
    assert menu.name == "智能助手"
    assert menu.component == "chat/index"
    assert menu.path == "/chat"
    assert menu.icon == "RobotOutlined"
    assert menu.type == "M"
    assert menu.is_builtin

    # 幂等：再跑不新增、不覆盖
    assert await seed_menus(db, chat.MENUS) == 0
    total = (await db.execute(select(Menu))).scalars().all()
    assert len(total) == 1


async def test_chat_seed_does_not_overwrite_existing(db) -> None:
    await seed_menus(db, chat.MENUS)
    await db.commit()
    m = (
        await db.execute(select(Menu).where(Menu.seed_key == "chat"))
    ).scalar_one()
    m.name, m.sort = "助手", 99
    await db.commit()

    assert await seed_menus(db, chat.MENUS) == 0
    db.expire_all()
    m = (
        await db.execute(select(Menu).where(Menu.seed_key == "chat"))
    ).scalar_one()
    assert (m.name, m.sort) == ("助手", 99)
