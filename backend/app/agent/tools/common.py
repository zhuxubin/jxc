"""Shared helpers for agent tools (design §5: generic tool protocol).

Kept dependency-free so every tool module can import it without pulling in the
ORM or graph. ``to_json`` serializes the compact UTF-8 JSON strings tools return
to the model; ``offset_for_page`` maps the flat ``page`` / ``page_size`` the
model supplies to the service-layer ``offset`` / ``limit``.
"""

from __future__ import annotations

import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

# Non-paginated reports cap at this many rows and must report ``total`` plus a
# ``truncated`` flag (design §5.2).
REPORT_LIMIT = 200


def offset_for_page(page: int, page_size: int) -> int:
    """Translate 1-based ``page`` / ``page_size`` into a 0-based offset.

    Clamped so a missing or non-positive page/size never yields a negative
    offset.
    """
    return max(0, (int(page) - 1) * int(page_size))


def _json_default(o: Any) -> Any:
    """Serialize types the stdlib encoder does not know (no floats for money)."""
    if isinstance(o, Decimal):
        return str(o)
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    if isinstance(o, UUID):
        return str(o)
    if isinstance(o, (set, frozenset)):
        return list(o)
    raise TypeError(f"Object of type {type(o).__name__} is not JSON serializable")


def to_json(obj: Any) -> str:
    """Compact UTF-8 JSON string for tool output.

    ``ensure_ascii=False`` keeps Chinese text readable; ``Decimal`` / ``date`` /
    ``datetime`` / ``UUID`` / ``set`` are handled so service results serialize
    without re-encoding amounts as floats.
    """
    return json.dumps(obj, ensure_ascii=False, default=_json_default)
