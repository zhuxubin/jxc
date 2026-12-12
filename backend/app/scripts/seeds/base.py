from dataclasses import dataclass, field


@dataclass
class SeedNode:
    key: str  # seed_key, e.g. "system.user.add"
    type: str  # D / M / B
    name: str
    perm: str | None = None
    path: str | None = None
    component: str | None = None
    icon: str | None = None
    sort: int = 0
    children: list["SeedNode"] = field(default_factory=list)
