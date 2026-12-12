from datetime import UTC, datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel


def _as_utc(v: datetime) -> datetime:
    # DB stores naive UTC; make it tz-aware so JSON output carries an offset.
    return v.replace(tzinfo=UTC) if v.tzinfo is None else v.astimezone(UTC)


UTCDateTime = Annotated[datetime, AfterValidator(_as_utc)]


class Page[T](BaseModel):
    items: list[T]
    total: int
