from app.scripts.seeds import business, chat, system
from app.scripts.seeds.base import SeedNode

# Register new modules' menu seeds here.
ALL_SEEDS: list[list[SeedNode]] = [system.MENUS, business.MENUS, chat.MENUS]
