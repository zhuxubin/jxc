from fastapi import APIRouter, Depends

from app.core.deps import require_perm
from app.main import app
from app.services.permission import get_user_menu_tree, get_user_perms
from tests.factories import login, make_menu, make_role, make_user


async def test_perms_union_of_enabled_roles(db):
    b1 = await make_menu(db, "B", "b1", perm="x:a")
    b2 = await make_menu(db, "B", "b2", perm="x:b")
    r1 = await make_role(db, "r1", menus=[b1])
    r2 = await make_role(db, "r2", menus=[b2])
    u = await make_user(db, "u", roles=[r1, r2])
    assert await get_user_perms(db, u) == {"x:a", "x:b"}


async def test_disabled_role_grants_nothing(db):
    page = await make_menu(db, "M", "p", perm="p:list")
    r = await make_role(db, "r", menus=[page], status=0)
    u = await make_user(db, "u", roles=[r])
    assert await get_user_perms(db, u) == set()
    assert await get_user_menu_tree(db, u) == []


async def test_disabled_menu_excluded(db):
    page = await make_menu(db, "M", "p", perm="p:list")
    btn = await make_menu(db, "B", "b", parent_id=page.id, perm="p:add", status=0)
    r = await make_role(db, "r", menus=[page, btn])
    u = await make_user(db, "u", roles=[r])
    assert await get_user_perms(db, u) == {"p:list"}


async def test_superuser_has_all_perms(db):
    await make_menu(db, "B", "b1", perm="x:a")
    await make_menu(db, "B", "b2", perm="x:off", status=0)
    await make_menu(db, "D", "d")
    u = await make_user(db, "root", superuser=True)
    assert await get_user_perms(db, u) == {"x:a"}


async def test_disabled_parent_prunes_children(db):
    d = await make_menu(db, "D", "dir", status=0)
    p = await make_menu(db, "M", "page", parent_id=d.id)
    g = await make_menu(db, "M", "grand", parent_id=p.id)
    r = await make_role(db, "r", menus=[d, p, g])
    u = await make_user(db, "u", roles=[r])
    assert await get_user_menu_tree(db, u) == []
    root = await make_user(db, "root", superuser=True)
    assert await get_user_menu_tree(db, root) == []


async def test_tree_sorted_and_excludes_buttons(db):
    d = await make_menu(db, "D", "dir", sort=1)
    p2 = await make_menu(db, "M", "p2", parent_id=d.id, sort=2)
    p1 = await make_menu(db, "M", "p1", parent_id=d.id, sort=1)
    b = await make_menu(db, "B", "btn", parent_id=p1.id, perm="p:add")
    d0 = await make_menu(db, "D", "dir0", sort=0)
    r = await make_role(db, "r", menus=[d, p2, p1, b, d0])
    u = await make_user(db, "u", roles=[r])
    tree = await get_user_menu_tree(db, u)
    assert [n.name for n in tree] == ["dir0", "dir"]
    assert [c.name for c in tree[1].children] == ["p1", "p2"]
    assert all(c.children == [] for c in tree[1].children)


async def test_require_perm_403(client, db):
    router = APIRouter()

    @router.get("/api/_test/perm", dependencies=[Depends(require_perm("a:b:c", "a:b:d"))])
    async def _perm():
        return {"ok": True}

    app.include_router(router)
    try:
        assert (await client.get("/api/_test/perm")).status_code == 401
        await make_user(db, "nop")
        r = await client.get("/api/_test/perm", headers=await login(client, "nop"))
        assert r.status_code == 403
        assert r.json()["detail"] == "没有操作权限"
        b = await make_menu(db, "B", "b", perm="a:b:d")
        role = await make_role(db, "r", menus=[b])
        await make_user(db, "yes", roles=[role])
        r = await client.get("/api/_test/perm", headers=await login(client, "yes"))
        assert r.status_code == 200
        await make_user(db, "root", superuser=True)
        r = await client.get("/api/_test/perm", headers=await login(client, "root"))
        assert r.status_code == 200
    finally:
        app.router.routes[:] = [x for x in app.router.routes if getattr(x, "path", "") != "/api/_test/perm"]


async def test_me_returns_user_perms_menus(client, db):
    d = await make_menu(db, "D", "dir", path="/d")
    p = await make_menu(db, "M", "page", parent_id=d.id, perm="p:list", path="/p")
    b = await make_menu(db, "B", "btn", parent_id=p.id, perm="p:add")
    r = await make_role(db, "r", menus=[d, p, b])
    await make_user(db, "u", roles=[r])
    resp = await client.get("/api/auth/me", headers=await login(client, "u"))
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == {"user", "perms", "menus"}
    assert body["user"]["username"] == "u"
    assert set(body["user"]) == {"id", "username", "nickname", "is_superuser"}
    assert body["perms"] == ["p:add", "p:list"]
    assert body["menus"][0]["name"] == "dir"
    assert body["menus"][0]["children"][0]["name"] == "page"
    assert (await client.get("/api/auth/me")).status_code == 401
