"""Client searching comments by keys and sessions with selects."""

from collections.abc import Sequence

from descanso.orm import (
    AsyncSession,
    OffsetPagination,
    Session,
    batch,
    field,
    select,
    single,
    source,
)
from .database import Database
from .mapping import retort
from .models import Article, Comment, Tag, User
from .repository import Repository


class CommentSearch:
    """Plain Python client finding keys of comments, calls are logged.

    Searches return keys in order of the database. `get_comments` and
    `resolve` answer in reverse order, so the session must restore it.
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self.calls: list[tuple[str, object]] = []
        self.hits: list[int] = []
        self.hidden: set[int] = set()
        self.error: Exception | None = None
        self.shifted = False
        self.page: dict[str, object] = {}

    def search(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 2,
    ) -> dict[str, object]:
        self.calls.append(("search", list(parent_ids)))
        found = [row["id"] for row in self._rows(parent_ids)]
        # the same object is returned for every page
        self.page.update(ids=found[offset:offset + limit], count=len(found))
        return self.page

    def search_published(
        self,
        parent_ids: Sequence[int],
        states: list[str] = ["published"],  # noqa: B006
    ) -> list[object]:
        """Search with a mutable default argument.

        A complete collection is reused without comparing such arguments.
        """
        self.calls.append(("search_published", list(parent_ids)))
        return [row["id"] for row in self._rows(parent_ids)]

    def search_one(self, parent_id: int) -> list[object]:
        self.calls.append(("search_one", parent_id))
        return [row["id"] for row in self._rows([parent_id])]

    def matches(self, parent_ids: Sequence[int]) -> dict[str, object]:
        self.calls.append(("matches", list(parent_ids)))
        rows = self._rows(parent_ids)
        hits = [{"id": row["id"], "parent": row["parent_id"]} for row in rows]
        return {"results": hits}

    def references(self, parent_id: int) -> list[str]:
        self.calls.append(("references", parent_id))
        return [f"c{row['id']}" for row in self._rows([parent_id])]

    def reference_page(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 1,
    ) -> dict[str, object]:
        self.calls.append(("reference_page", offset))
        refs = [f"c{row['id']}" for row in self._rows(parent_ids)]
        return {"refs": refs[offset:offset + limit], "count": len(refs)}

    def resolve(self, external_ids: Sequence[str]) -> list[dict[str, object]]:
        self.calls.append(("resolve", list(external_ids)))
        found = [
            {"external_id": external_id, "id": int(external_id[1:])}
            for external_id in external_ids
        ]
        return found[::-1]

    def find(self) -> list[int]:
        self.calls.append(("find", None))
        if self.error is not None:
            raise self.error
        return self.hits

    def moved(self, parent_id: int) -> list[dict[str, object]]:
        """Return comments of the article as comments of the next one."""
        self.calls.append(("moved", parent_id))
        rows = self._rows([parent_id])
        return [{"id": row["id"], "parent": parent_id + 1} for row in rows]

    def shared_refs(self, parent_ids: Sequence[int]) -> list[str]:
        """Return a reference shared by articles and one of an article."""
        self.calls.append(("shared_refs", list(parent_ids)))
        return ["shared", "specific"]

    def resolve_shared(
        self,
        external_ids: Sequence[str],
    ) -> list[dict[str, object]]:
        self.calls.append(("resolve_shared", list(external_ids)))
        targets = {"shared": [10, 12], "specific": [11]}
        return [
            {"ref": ref, "id": comment_id}
            for ref in external_ids
            for comment_id in targets[ref]
        ]

    def lookup(self, ids: Sequence[int]) -> list[str]:
        self.calls.append(("lookup", list(ids)))
        rows = [row for row in self.db.comments if row["id"] in ids]
        return [f"u{row['id']}" for row in rows]

    def lookup_one(self, comment_id: int) -> list[str]:
        self.calls.append(("lookup_one", comment_id))
        return self.lookup([comment_id])

    def get_by_uuid(self, uuid: str) -> list[Comment]:
        """Return the comment, the next one if `shifted` is set."""
        self.calls.append(("get_by_uuid", uuid))
        comment_id = int(uuid[1:]) + (1 if self.shifted else 0)
        rows = [row for row in self.db.comments if row["id"] == comment_id]
        return retort.load(rows, list[Comment])

    def get_comments(self, ids: Sequence[int]) -> list[Comment]:
        self.calls.append(("get_comments", list(ids)))
        rows = [
            row for row in self.db.comments
            if row["id"] in ids and row["id"] not in self.hidden
        ]
        return retort.load(rows[::-1], list[Comment])

    def _rows(self, parent_ids: Sequence[int]) -> list[dict[str, object]]:
        return [
            row for row in self.db.comments if row["parent_id"] in parent_ids
        ]


class AsyncCommentSearch(CommentSearch):
    async def search_async(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 2,
    ) -> dict[str, object]:
        return self.search(parent_ids, offset, limit)


class SearchSources:
    """Sources of articles and their relationships except comments."""

    articles = source(Repository.get_articles, model=Article)
    users = source(Repository.get_users, model=User, by={"id": "ids"})
    tags = source(
        Repository.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
    )
    comments = source(
        CommentSearch.get_comments,
        model=Comment,
        by={"id": batch("ids", size=100)},
    )
    find = select(CommentSearch.find, model=Comment, keys=field)


class SearchSession(SearchSources, Session):
    """Comments are found by lists of articles and grouped by their field."""

    search = select(
        CommentSearch.search,
        model=Comment,
        keys=field.ids,
        by={"parent_id": batch("parent_ids", size=20)},
        pagination=OffsetPagination(limit=2, total=field.count),
    )


class SingleSearchSession(SearchSources, Session):
    """Comments are found for every article separately."""

    search = select(
        CommentSearch.search_one,
        model=Comment,
        keys=field,
        by={"parent_id": single("parent_id")},
    )


class MatchesSession(SearchSources, Session):
    """Found keys are grouped by articles named in the response."""

    search = select(
        CommentSearch.matches,
        model=Comment,
        keys=field.results.each().id,
        group_by=field.results.each().parent,
        by={"parent_id": "parent_ids"},
    )


class ReferenceSession(SearchSources, Session):
    """External keys of comments are resolved to their primary keys."""

    search = select(
        CommentSearch.references,
        model=Comment,
        keys=field,
        by={"parent_id": single("parent_id")},
        resolve_by="external_id",
    )
    resolve = select(
        CommentSearch.resolve,
        model=Comment,
        keys=field.each().id,
        group_by=field.each().external_id,
        by={"external_id": batch("external_ids", size=50)},
    )


class AsyncSearchSession(SearchSources, AsyncSession):
    search = select(
        AsyncCommentSearch.search_async,
        model=Comment,
        keys=field.ids,
        by={"parent_id": "parent_ids"},
        pagination=OffsetPagination(limit=2, total=field.count),
    )
