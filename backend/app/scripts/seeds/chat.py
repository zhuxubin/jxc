from app.scripts.seeds.base import SeedNode

# 顶级页面「智能助手」。sort=60 排在报表中心（50）之后、系统管理（100）之前。
# 图标 RobotOutlined 由前端 Task 6 加入白名单；未加入前菜单可能显示兜底图标。
MENUS: list[SeedNode] = [
    SeedNode(
        "chat",
        "M",
        "智能助手",
        perm="chat:chat:list",
        path="/chat",
        component="chat/index",
        icon="RobotOutlined",
        sort=60,
    ),
]
