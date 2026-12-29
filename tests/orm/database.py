"""In-memory database client returning raw rows and counting calls."""

from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import TypeVar

_T = TypeVar("_T")


class DatabaseError(Exception):
    pass


@dataclass
class Database:
    """Source of raw rows, calls are counted by table name."""

    articles: list[dict[str, object]] = field(default_factory=list)
    users: list[dict[str, object]] = field(default_factory=list)
    tags: list[dict[str, object]] = field(default_factory=list)
    comments: list[dict[str, object]] = field(default_factory=list)
    digest: dict[str, object] = field(default_factory=dict)
    groups: list[list[dict[str, object]]] = field(default_factory=list)
    failing_offsets: set[int] = field(default_factory=set)
    unavailable: Counter[str] = field(default_factory=Counter)
    overstated_total: int = 0
    max_page_size: int = 1000
    max_calls: int = 1000
    calls: Counter[str] = field(default_factory=Counter)

    def get_articles(
        self,
        offset: int = 0,
        limit: int = 2,
    ) -> list[dict[str, object]]:
        self._count("articles")
        return self._slice(self.articles, offset, limit)

    def get_article_page(
        self,
        offset: int = 0,
        limit: int = 2,
    ) -> dict[str, object]:
        self._count("articles/page")
        return {
            "count": self._total(self.articles),
            "results": self._slice(self.articles, offset, limit),
        }

    def get_users(self, ids: Sequence[int]) -> list[dict[str, object]]:
        self._count("users")
        return [user for user in self.users if user.get("id") in ids]

    def get_users_by_email(
        self,
        emails: Sequence[str],
    ) -> list[dict[str, object]]:
        self._count("users/email")
        return [user for user in self.users if user["email"] in emails]

    def get_tags(self, ids: Sequence[int]) -> dict[str, object]:
        self._count("tags")
        tags = [tag for tag in self.tags if tag["id"] in ids]
        return {"data": {"tags": tags}}

    def get_comments(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 50,
    ) -> dict[str, object]:
        self._count("comments")
        found = [c for c in self.comments if c["parent_id"] in parent_ids]
        return {
            "data": {"comments": self._slice(found, offset, limit)},
            "meta": {"total": self._total(found)},
        }

    def get_groups(self, offset: int = 0, limit: int = 2) -> dict[str, object]:
        self._count("groups")
        page = self._slice(self.groups, offset, limit)
        return {
            "groups": [{"users": users} for users in page],
            "total": len(self.groups),
        }

    def get_digest(self) -> dict[str, object]:
        self._count("digest")
        return self.digest

    def count_users(self) -> int:
        self._count("users/count")
        return len(self.users)

    def _count(self, table: str) -> None:
        self.calls[table] += 1
        if self.calls.total() > self.max_calls:
            message = "Too many calls"
            raise AssertionError(message)

    def _slice(self, items: list[_T], offset: int, limit: int) -> list[_T]:
        if offset in self.failing_offsets:
            self.failing_offsets.remove(offset)
            raise DatabaseError
        return items[offset:offset + min(limit, self.max_page_size)]

    def _total(self, items: Sequence[object]) -> int:
        return len(items) + self.overstated_total
