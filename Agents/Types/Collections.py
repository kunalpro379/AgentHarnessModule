from __future__ import annotations

from typing import Any, Generic, TypeVar

T = TypeVar("T")


class PaginatedList(Generic[T]):
    def __init__(self, items: list[T], total: int | None = None,
                 offset: int = 0, limit: int | None = None) -> None:
        self.items = list(items)
        self.total = total if total is not None else len(self.items)
        self.offset = offset
        self.limit = limit if limit is not None else len(self.items)

    def to_dict(self) -> dict[str, Any]:
        return {"items": self.items, "total": self.total,
                "offset": self.offset, "limit": self.limit}
