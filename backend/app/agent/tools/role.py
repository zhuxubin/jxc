"""Role / menu management tools for the chatbot agent.

These tools wrap the **existing** services in :mod:`app.services.role` — no
business logic is reimplemented here. Each tool is a thin adapter that:

* receives keyword arguments from the LLM (validated by its ``args_schema``),
* calls the existing service with the request-scoped ``db`` session (injected by
  :func:`app.agent.tools.base.run_tool`), and
* returns a plain ``str`` for the model to read back.

The ``required_perm`` strings are the RBAC permission keys Task 4's graph checks
before dispatching; keep them verbatim.
"""

from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.base import tool_def
from app.models import Menu
from app.schemas.role import RoleCreate
from app.services import role as role_svc


# ------------------------------------------------------------------ schemas


class ListRolesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = None


class ListMenusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssignRolePermissionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role_id: int
    menu_ids: list[int]


# ------------------------------------------------------------------- tools


@tool_def(
    "list_roles",
    "按名称模糊查询角色列表（最多 20 条），返回角色 id/name/code。",
    required_perm="system:role:list",
    kind="read",
    args_schema=ListRolesIn,
)
async def list_roles(db: AsyncSession, name: str | None = None) -> str:
    rows, total = await role_svc.list_roles(
        db, name=name, status=None, offset=0, limit=20
    )
    data = [
        {"id": r.id, "name": r.name, "code": r.code, "status": r.status}
        for r in rows
    ]
    return json.dumps({"total": total, "rows": data}, ensure_ascii=False)


@tool_def(
    "list_menus",
    "查询全量菜单（含按钮），返回 id/name/perm/type 供权限匹配。",
    required_perm="system:menu:list",
    kind="read",
    args_schema=ListMenusIn,
)
async def list_menus(db: AsyncSession) -> str:
    rows = await db.execute(
        select(Menu.id, Menu.name, Menu.perm, Menu.type).order_by(Menu.sort, Menu.id)
    )
    data = [
        {"id": mid, "name": mname, "perm": mperm, "type": mtype}
        for mid, mname, mperm, mtype in rows
    ]
    return json.dumps(data, ensure_ascii=False)


@tool_def(
    "create_role",
    "创建一个角色。需提供 name（角色名）和 code（角色编码，字母数字下划线）。",
    required_perm="system:role:add",
    kind="write",
    args_schema=RoleCreate,
)
async def create_role(
    db: AsyncSession,
    name: str,
    code: str,
    sort: int = 0,
    status: Literal[0, 1] = 1,
    remark: str | None = None,
) -> str:
    role = await role_svc.create_role(
        db,
        RoleCreate(name=name, code=code, sort=sort, status=status, remark=remark),
    )
    return f"已创建角色 id={role.id} name={role.name}"


@tool_def(
    "assign_role_permissions",
    "为角色分配菜单/权限：传入 role_id 和 menu_ids 列表（全量覆盖）。",
    required_perm="system:role:assign-perm",
    kind="write",
    args_schema=AssignRolePermissionsIn,
)
async def assign_role_permissions(
    db: AsyncSession, role_id: int, menu_ids: list[int]
) -> str:
    await role_svc.set_menu_ids(db, role_id, menu_ids)
    return f"已分配 {len(menu_ids)} 个权限"
