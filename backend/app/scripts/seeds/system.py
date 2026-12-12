from app.scripts.seeds.base import SeedNode


def _buttons(prefix: str, perm_prefix: str, items: list[tuple[str, str]]) -> list[SeedNode]:
    return [
        SeedNode(f"{prefix}.{k}", "B", name, perm=f"{perm_prefix}:{k}", sort=i)
        for i, (k, name) in enumerate(items, start=1)
    ]


MENUS: list[SeedNode] = [
    SeedNode(
        "system", "D", "系统管理", path="/system", icon="SettingOutlined", sort=100,
        children=[
            SeedNode(
                "system.user", "M", "用户管理", perm="system:user:list", path="/system/user",
                component="system/user", icon="UserOutlined", sort=1,
                children=_buttons("system.user", "system:user", [
                    ("add", "新增"), ("edit", "编辑"), ("delete", "删除"),
                    ("reset-pwd", "重置密码"), ("assign-role", "分配角色"),
                ]),
            ),
            SeedNode(
                "system.role", "M", "角色管理", perm="system:role:list", path="/system/role",
                component="system/role", icon="TeamOutlined", sort=2,
                children=_buttons("system.role", "system:role", [
                    ("add", "新增"), ("edit", "编辑"), ("delete", "删除"), ("assign-perm", "分配权限"),
                ]),
            ),
            SeedNode(
                "system.menu", "M", "菜单管理", perm="system:menu:list", path="/system/menu",
                component="system/menu", icon="MenuOutlined", sort=3,
                children=_buttons("system.menu", "system:menu", [
                    ("add", "新增"), ("edit", "编辑"), ("delete", "删除"),
                ]),
            ),
        ],
    ),
]
