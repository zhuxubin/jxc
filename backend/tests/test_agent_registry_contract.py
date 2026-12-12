"""Registry contract for the agent tool table (design §10.1, §6.1–§6.5).

This file pins the metadata of every tool delivered so far: the 4 RBAC tools,
the 25 base-data tools (Task 2), the 13 purchase / purchase-return tools
(Task 3A), the 13 sales / sales-return tools (Task 3B) and the 8 stock /
stock-check + 2 report tools (Task 4) — 65 tools in total. The registry is
asserted as an *exact* set; every registered tool must always satisfy the
generic protocol (``extra="forbid"``, no actor fields, write tools ship a
summarizer).
"""

from __future__ import annotations

import pytest

from app.agent.tools import get_langchain_tools, get_meta
from app.agent.tools.base import _TOOLS

# name -> (required_perm, kind)
RBAC_TOOLS: dict[str, tuple[str | None, str]] = {
    "list_roles": ("system:role:list", "read"),
    "list_menus": ("system:menu:list", "read"),
    "create_role": ("system:role:add", "write"),
    "assign_role_permissions": ("system:role:assign-perm", "write"),
}

CATALOG_TOOLS: dict[str, tuple[str | None, str]] = {
    "list_categories": ("base:category:list", "read"),
    "create_category": ("base:category:add", "write"),
    "update_category": ("base:category:edit", "write"),
    "delete_category": ("base:category:delete", "write"),
    "list_suppliers": ("base:supplier:list", "read"),
    "create_supplier": ("base:supplier:add", "write"),
    "update_supplier": ("base:supplier:edit", "write"),
    "delete_supplier": ("base:supplier:delete", "write"),
    "list_customers": ("base:customer:list", "read"),
    "create_customer": ("base:customer:add", "write"),
    "update_customer": ("base:customer:edit", "write"),
    "delete_customer": ("base:customer:delete", "write"),
    "list_warehouses": ("base:warehouse:list", "read"),
    "get_category_options": (None, "read"),
    "get_supplier_options": (None, "read"),
    "get_customer_options": (None, "read"),
    "get_warehouse_options": (None, "read"),
    "create_warehouse": ("base:warehouse:add", "write"),
    "update_warehouse": ("base:warehouse:edit", "write"),
}

PRODUCT_TOOLS: dict[str, tuple[str | None, str]] = {
    "list_products": ("base:product:list", "read"),
    "get_product": ("base:product:list", "read"),
    "search_skus": (None, "read"),
    "create_product": ("base:product:add", "write"),
    "update_product": ("base:product:edit", "write"),
    "set_product_status": ("base:product:status", "write"),
}

PURCHASE_TOOLS: dict[str, tuple[str | None, str]] = {
    "list_purchase_orders": ("purchase:order:list", "read"),
    "get_purchase_order": ("purchase:order:list", "read"),
    "create_purchase_order": ("purchase:order:add", "write"),
    "update_purchase_order": ("purchase:order:edit", "write"),
    "delete_purchase_order": ("purchase:order:edit", "write"),
    "audit_purchase_order": ("purchase:order:audit", "write"),
    "list_purchase_returnable_items": (None, "read"),
    "list_purchase_returns": ("purchase:return:list", "read"),
    "get_purchase_return": ("purchase:return:list", "read"),
    "create_purchase_return": ("purchase:return:add", "write"),
    "update_purchase_return": ("purchase:return:edit", "write"),
    "delete_purchase_return": ("purchase:return:edit", "write"),
    "audit_purchase_return": ("purchase:return:audit", "write"),
}

SALES_TOOLS: dict[str, tuple[str | None, str]] = {
    "list_sales_orders": ("sales:order:list", "read"),
    "get_sales_order": ("sales:order:list", "read"),
    "create_sales_order": ("sales:order:add", "write"),
    "update_sales_order": ("sales:order:edit", "write"),
    "delete_sales_order": ("sales:order:edit", "write"),
    "audit_sales_order": ("sales:order:audit", "write"),
    "list_sales_returnable_items": (None, "read"),
    "list_sales_returns": ("sales:return:list", "read"),
    "get_sales_return": ("sales:return:list", "read"),
    "create_sales_return": ("sales:return:add", "write"),
    "update_sales_return": ("sales:return:edit", "write"),
    "delete_sales_return": ("sales:return:edit", "write"),
    "audit_sales_return": ("sales:return:audit", "write"),
}

STOCK_TOOLS: dict[str, tuple[str | None, str]] = {
    "list_stock": ("stock:stock:list", "read"),
    "list_stock_logs": ("stock:log:list", "read"),
    "list_stock_checks": ("stock:check:list", "read"),
    "get_stock_check": ("stock:check:list", "read"),
    "create_stock_check": ("stock:check:add", "write"),
    "update_stock_check": ("stock:check:edit", "write"),
    "delete_stock_check": ("stock:check:edit", "write"),
    "audit_stock_check": ("stock:check:audit", "write"),
}

REPORT_TOOLS: dict[str, tuple[str | None, str]] = {
    "get_inout_report": ("report:inout:list", "read"),
    "get_sales_report": ("report:sales:list", "read"),
}

# The tools that record the acting user; the graph injects ``actor_id``.
PURCHASE_ACTOR_TOOLS = frozenset(
    {
        "create_purchase_order",
        "create_purchase_return",
        "audit_purchase_order",
        "audit_purchase_return",
    }
)
SALES_ACTOR_TOOLS = frozenset(
    {
        "create_sales_order",
        "create_sales_return",
        "audit_sales_order",
        "audit_sales_return",
    }
)
STOCK_ACTOR_TOOLS = frozenset({"create_stock_check", "audit_stock_check"})
ACTOR_TOOLS = PURCHASE_ACTOR_TOOLS | SALES_ACTOR_TOOLS | STOCK_ACTOR_TOOLS

# Returnable-item lookup is open to either "see orders" or "add a return".
PURCHASE_ANY_OF_TOOLS = {
    "list_purchase_returnable_items": ["purchase:order:list", "purchase:return:add"],
}
SALES_ANY_OF_TOOLS = {
    "list_sales_returnable_items": ["sales:order:list", "sales:return:add"],
}
ANY_OF_TOOLS = {**PURCHASE_ANY_OF_TOOLS, **SALES_ANY_OF_TOOLS}

NEW_TOOLS = {**CATALOG_TOOLS, **PRODUCT_TOOLS}
ALL_TOOLS = {
    **RBAC_TOOLS,
    **NEW_TOOLS,
    **PURCHASE_TOOLS,
    **SALES_TOOLS,
    **STOCK_TOOLS,
    **REPORT_TOOLS,
}
LOGIN_ONLY_TOOLS = (
    "get_category_options",
    "get_supplier_options",
    "get_customer_options",
    "get_warehouse_options",
    "search_skus",
)
# Tools with a per-tool confirm-card summarizer (Task 2 + Task 3A + Task 3B + Task 4).
SUMMARISED_WRITE_TOOLS = {
    name: perm_kind
    for name, perm_kind in {
        **NEW_TOOLS,
        **PURCHASE_TOOLS,
        **SALES_TOOLS,
        **STOCK_TOOLS,
    }.items()
    if perm_kind[1] == "write"
}
RESERVED_FIELDS = frozenset({"actor_id", "created_by", "audited_by", "user_id"})


def test_this_task_registers_25_new_tools() -> None:
    assert len(CATALOG_TOOLS) == 19
    assert len(PRODUCT_TOOLS) == 6
    assert len(NEW_TOOLS) == 25


def test_purchase_batch_registers_13_tools() -> None:
    assert len(PURCHASE_TOOLS) == 13


def test_sales_batch_registers_13_tools() -> None:
    assert len(SALES_TOOLS) == 13


def test_stock_batch_registers_8_tools() -> None:
    assert len(STOCK_TOOLS) == 8


def test_report_batch_registers_2_tools() -> None:
    assert len(REPORT_TOOLS) == 2


def test_stock_actor_tools_are_create_and_audit() -> None:
    assert {name for name in STOCK_TOOLS if get_meta(name).needs_actor} == {
        "create_stock_check",
        "audit_stock_check",
    }
    assert STOCK_TOOLS["delete_stock_check"] == ("stock:check:edit", "write")


def test_report_tools_take_the_designed_arguments() -> None:
    assert set(_TOOLS["get_inout_report"][2].model_fields) == {
        "start_date",
        "end_date",
        "category_id",
        "keyword",
    }
    assert set(_TOOLS["get_sales_report"][2].model_fields) == {
        "start_date",
        "end_date",
        "group_by",
    }


def test_registry_is_exactly_the_65_known_tools() -> None:
    assert len(ALL_TOOLS) == 65
    assert set(_TOOLS) == set(ALL_TOOLS)


@pytest.mark.parametrize("name", sorted(ALL_TOOLS))
def test_tool_metadata_matches_design(name: str) -> None:
    perm, kind = ALL_TOOLS[name]
    meta = get_meta(name)
    assert meta.name == name
    assert meta.required_perm == perm
    assert meta.kind == kind
    assert meta.needs_actor is (name in ACTOR_TOOLS)
    assert meta.any_of_perms == ANY_OF_TOOLS.get(name)
    assert meta.description.strip()


@pytest.mark.parametrize("name", sorted(ACTOR_TOOLS))
def test_actor_tools_are_write_tools(name: str) -> None:
    assert get_meta(name).kind == "write"


def test_returnable_tools_match_any_of_permissions() -> None:
    assert set(ANY_OF_TOOLS) == {
        "list_purchase_returnable_items",
        "list_sales_returnable_items",
    }
    for meta in (get_meta(name) for name in ANY_OF_TOOLS):
        assert meta.required_perm is None
        assert meta.kind == "read"
    assert get_meta("list_purchase_returnable_items").any_of_perms == [
        "purchase:order:list",
        "purchase:return:add",
    ]
    assert get_meta("list_sales_returnable_items").any_of_perms == [
        "sales:order:list",
        "sales:return:add",
    ]


@pytest.mark.parametrize("name", LOGIN_ONLY_TOOLS)
def test_login_only_tools_need_no_permission(name: str) -> None:
    meta = get_meta(name)
    assert meta.required_perm is None
    assert meta.kind == "read"


@pytest.mark.parametrize("name", sorted(ALL_TOOLS))
def test_tool_schemas_forbid_extra(name: str) -> None:
    schema = _TOOLS[name][2]
    assert schema.model_config.get("extra") == "forbid"


def test_every_registered_schema_forbids_extra() -> None:
    for name, (_fn, _meta, schema) in _TOOLS.items():
        assert schema.model_config.get("extra") == "forbid", name


def test_no_schema_accepts_actor_fields() -> None:
    for name, (_fn, _meta, schema) in _TOOLS.items():
        assert not RESERVED_FIELDS & set(schema.model_fields), name


@pytest.mark.parametrize("name", sorted(SUMMARISED_WRITE_TOOLS))
def test_write_tools_ship_a_summarizer(name: str) -> None:
    assert get_meta(name).summarizer is not None


def test_langchain_tools_expose_the_whole_registry() -> None:
    assert {tool.name for tool in get_langchain_tools()} == set(_TOOLS)
