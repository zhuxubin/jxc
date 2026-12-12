"""Agent tool registry public surface.

Importing :mod:`app.agent.tools` triggers registration of all tool modules
(``role``, ``catalog``, ``product``, …) via side-effect imports. Task 4's graph
consumes only the helpers re-exported below.
"""

from app.agent.tools import (  # noqa: F401  (registers tools)
    catalog,
    common,
    product,
    purchase,
    report,
    role,
    sales,
    stock,
)
from app.agent.tools.base import (
    ToolMeta,
    get_langchain_tools,
    get_meta,
    run_tool,
    tool_def,
)
from app.agent.tools.common import REPORT_LIMIT, offset_for_page, to_json

__all__ = [
    "ToolMeta",
    "get_langchain_tools",
    "get_meta",
    "run_tool",
    "tool_def",
    "to_json",
    "offset_for_page",
    "REPORT_LIMIT",
]
