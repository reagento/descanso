"""Related models loaded by a descanso.orm session from memory."""

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

from adaptix import Retort

from descanso.orm import (
    AsyncSession,
    OffsetPagination,
    Registry,
    Relationship,
    Session,
    field,
    local,
    remote,
    source,
)
from descanso.orm.adaptix import orm_recipe


@dataclass
class User:
    id: int
    name: str


@dataclass
class Tag:
    id: int
    name: str


@dataclass
class Comment:
    id: int
    parent_id: int
    text: str
    author_id: int
    author: User


@dataclass
class Article:
    id: int
    title: str
    author_id: int
    tag_ids: list[int]
    author: User
    tags: list[Tag]
    comments: list[Comment]


@dataclass
class TagList:
    tags: list[Tag]


@dataclass
class TagsResponse:
    data: TagList


@dataclass
class CommentsPage:
    results: list[Comment]
    count: int


def make_registry() -> Registry:
    mappers = Registry()
    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
            "tags": Relationship(Tag, remote.id.in_(local.tag_ids)),
            "comments": Relationship(Comment, local.id == remote.parent_id),
        },
    )
    mappers.map_imperatively(
        Comment,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
        },
    )
    mappers.map_imperatively(User)
    mappers.map_imperatively(Tag)
    mappers.configure()
    return mappers


REGISTRY = make_registry()
RETORT = Retort(recipe=orm_recipe(REGISTRY))


class Source:
    """In-memory source of models."""

    def __init__(self, articles: int) -> None:
        self.articles = [
            {
                "id": i,
                "title": f"article{i}",
                "author_id": i % 35,
                "tag_ids": list(range(i * 7, i * 7 + 10)),
            }
            for i in range(articles)
        ]
        self._users = {i: {"id": i, "name": f"user{i}"} for i in range(200)}
        self._tags = {
            i: {"id": i, "name": f"tag{i}"} for i in range(articles * 7 + 10)
        }
        self._comments: dict[int, list[dict[str, object]]] = {}
        for i in range(articles * 3):
            self._comments.setdefault(i % articles, []).append(
                {
                    "id": i,
                    "parent_id": i % articles,
                    "text": "text",
                    "author_id": i % 150,
                },
            )

    def get_articles(self) -> list[Article]:
        return RETORT.load(self.articles, list[Article])

    async def get_articles_async(self) -> list[Article]:
        return self.get_articles()

    def get_users(self, ids: Sequence[int]) -> list[User]:
        return RETORT.load([self._users[i] for i in ids], list[User])

    def get_tags(self, ids: Sequence[int]) -> TagsResponse:
        tags = {"data": {"tags": [self._tags[i] for i in ids]}}
        return RETORT.load(tags, TagsResponse)

    def get_comments(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 50,
    ) -> CommentsPage:
        found = [c for i in parent_ids for c in self._comments.get(i, [])]
        page = {"results": found[offset:offset + limit], "count": len(found)}
        return RETORT.load(page, CommentsPage)


class SourceSessionMixin:
    articles = source(Source.get_articles, model=Article)
    users = source(
        Source.get_users,
        model=User,
        by={"id": "ids"},
        batch_size=100,
    )
    tags = source(
        Source.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
        batch_size=500,
    )
    comments = source(
        Source.get_comments,
        model=Comment,
        path=field.results,
        by={"parent_id": "parent_ids"},
        batch_size=20,
        pagination=OffsetPagination(limit=50, total=field.count),
    )


class SourceSession(SourceSessionMixin, Session):
    pass


class AsyncSourceSession(SourceSessionMixin, AsyncSession):
    async_articles = source(Source.get_articles_async, model=Article)


class OrmBenchmark:
    """Loading relationships of all articles with a sync session."""

    def __init__(self, articles: int) -> None:
        self._session = SourceSession(REGISTRY, {Source: Source(articles)})

    def resolve_cold(self) -> list[Article]:
        """Load all related models, the identity map is cleared first."""
        self._session.identity_map.clear()
        return self._session.articles()

    def resolve_warm(self) -> list[Article]:
        """Find related models in the identity map filled by previous calls.

        Articles themselves are read again.
        """
        return self._session.articles()


class AsyncOrmBenchmark:
    """Loading relationships of all articles with an async session.

    Calls run in one event loop closed together with the benchmark.
    """

    def __init__(self, articles: int) -> None:
        clients = {Source: Source(articles)}
        self._session = AsyncSourceSession(REGISTRY, clients)
        self._loop = asyncio.new_event_loop()

    def __del__(self) -> None:
        self._loop.close()

    def resolve_cold(self) -> list[Article]:
        """Load all related models, the identity map is cleared first."""
        self._session.identity_map.clear()
        return self._loop.run_until_complete(
            self._session.async_articles(),
        )
