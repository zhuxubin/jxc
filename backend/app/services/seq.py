"""单据号生成：`前缀 + yyyyMMdd + 4 位当日流水`，同日前缀内递增。

只读库内已有单号取最大值 +1，不 commit，由调用方所在事务提交。
同一会话内连续取号（尚未落库）时用 `db.info` 预占，避免同事务内重复。
"""

from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

_RESERVED_KEY = "seq_reserved"


async def next_no(db: AsyncSession, prefix: str, column: Any) -> str:
    key = f"{prefix}{date.today():%Y%m%d}"

    max_no = (
        await db.execute(select(func.max(column)).where(column.like(f"{key}%")))
    ).scalar()
    db_max = 0
    if max_no:
        suffix = str(max_no)[len(key) :]
        if suffix.isdigit():
            db_max = int(suffix)

    reserved: dict[str, int] = db.info.setdefault(_RESERVED_KEY, {})
    n = max(db_max, reserved.get(key, 0)) + 1
    reserved[key] = n
    return f"{key}{n:04d}"
