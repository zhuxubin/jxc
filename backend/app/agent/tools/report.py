"""Inventory / sales report tools for the chatbot agent (design §6.5).

Both tools forward to the **existing** :mod:`app.services.report`: period
attribution by ``biz_date``, the opening/in/out/closing formulas, the sales
discount allocation and the "gross profit uses the current reference purchase
price" estimate all stay in the service (design §5.3).

The service returns every row, so the wrappers cap the output at
:data:`~app.agent.tools.common.REPORT_LIMIT` rows and always report the *true*
``total`` plus a ``truncated`` flag (design §5.2): the model must never present
a truncated result as the full set.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.tools.base import tool_def
from app.agent.tools.common import REPORT_LIMIT, to_json
from app.services import report as report_svc

_INOUT_NOTE = "毛利按规格当前参考进价估算，仅供参考，非精确财务成本"
_SALES_NOTE = "金额为实收；按规格统计的毛利按规格当前参考进价估算，仅供参考"


class InoutReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date | None = None
    end_date: date | None = None
    category_id: int | None = Field(default=None, ge=1)
    keyword: str | None = Field(default=None, max_length=64)


class SalesReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_date: date | None = None
    end_date: date | None = None
    group_by: Literal["day", "sku"] = "day"


def _payload(rows: list, note: str) -> str:
    data = [row.model_dump() for row in rows]
    total = len(data)
    return to_json(
        {
            "total": total,
            "truncated": total > REPORT_LIMIT,
            "row_limit": REPORT_LIMIT,
            "note": note,
            "rows": data[:REPORT_LIMIT],
        }
    )


@tool_def(
    "get_inout_report",
    "查询进销存报表（按业务日期归期，不分页，最多返回前 200 行并带 total/truncated）："
    "可按日期区间、分类、关键词筛选；每行返回期初、入库、出库、期末数量、"
    "采购金额、销售金额和估算毛利（按规格当前参考进价估算，非精确成本）。",
    required_perm="report:inout:list",
    kind="read",
    args_schema=InoutReportIn,
)
async def get_inout_report(
    db: AsyncSession,
    start_date: date | None = None,
    end_date: date | None = None,
    category_id: int | None = None,
    keyword: str | None = None,
) -> str:
    rows = await report_svc.inout_report(
        db,
        start_date=start_date,
        end_date=end_date,
        category_id=category_id,
        keyword=keyword,
    )
    return _payload(rows, _INOUT_NOTE)


@tool_def(
    "get_sales_report",
    "查询销售报表（只统计已审核单据，按业务日期，不分页，最多返回前 200 行并带 total/truncated）："
    "group_by=day 按日期返回单数/数量/实收金额；group_by=sku 按规格返回数量/实收金额/估算毛利。",
    required_perm="report:sales:list",
    kind="read",
    args_schema=SalesReportIn,
)
async def get_sales_report(
    db: AsyncSession,
    start_date: date | None = None,
    end_date: date | None = None,
    group_by: Literal["day", "sku"] = "day",
) -> str:
    rows = await report_svc.sales_report(
        db,
        start_date=start_date,
        end_date=end_date,
        group_by=group_by,
    )
    return _payload(list(rows), _SALES_NOTE)
