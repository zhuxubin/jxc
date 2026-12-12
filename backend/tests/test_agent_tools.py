from sqlalchemy import select

from app.agent.llm import get_llm
from app.agent.tools import get_langchain_tools, get_meta, run_tool
from app.models import Role
from app.services import role as svc
from tests.factories import make_menu, make_role


async def test_tool_metadata():
    m = get_meta("create_role")
    assert m.kind == "write" and m.required_perm == "system:role:add"
    assert get_meta("list_roles").required_perm == "system:role:list"
    assert get_meta("list_menus").required_perm == "system:menu:list"
    assert get_meta("assign_role_permissions").required_perm == "system:role:assign-perm"
    assert get_meta("list_roles").kind == "read"
    assert get_meta("assign_role_permissions").kind == "write"
    # The registry grows as inventory tools land; the exact contract lives in
    # tests/test_agent_registry_contract.py, this only pins the RBAC tools.
    assert {t.name for t in get_langchain_tools()} >= {
        "list_roles",
        "list_menus",
        "create_role",
        "assign_role_permissions",
    }


def test_get_llm_returns_unbound_model(monkeypatch):
    # The openai SDK enforces non-empty credentials at construction time, so
    # exercise get_llm with a configured key (Task 5 guards unconfigured calls
    # with a 503 before reaching here).
    monkeypatch.setenv("ARK_API_KEY", "test-key")
    monkeypatch.setenv("ARK_MODEL", "test-model")
    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        llm = get_llm()
        # bind_tools on the returned model must succeed (Task 4 does this)
        bound = llm.bind_tools(get_langchain_tools())
        assert bound is not None
    finally:
        get_settings.cache_clear()


async def test_create_role_tool_writes_db(db):
    out = await run_tool("create_role", {"name": "仓管", "code": "wh"}, db)
    assert "仓管" in out
    role = (await db.execute(select(Role).where(Role.code == "wh"))).scalar_one()
    assert role.name == "仓管"


async def test_list_roles_tool(db):
    await make_role(db, "alpha")
    await make_role(db, "beta")
    out = await run_tool("list_roles", {"name": "alpha"}, db)
    assert "alpha" in out
    assert "beta" not in out


async def test_list_menus_tool(db):
    await make_menu(db, "M", "商品管理", perm="product:view")
    await make_menu(db, "B", "新增商品", perm="product:add")
    out = await run_tool("list_menus", {}, db)
    assert "product:view" in out
    assert "product:add" in out


async def test_assign_permissions_tool(db):
    role = await make_role(db, "r1")
    m = await make_menu(db, "B", "perm1", perm="x:y")
    out = await run_tool(
        "assign_role_permissions", {"role_id": role.id, "menu_ids": [m.id]}, db
    )
    assert "1" in out
    assert await svc.get_menu_ids(db, role.id) == [m.id]
