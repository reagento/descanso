"""Related models loaded by a descanso.orm session from memory."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

from adaptix import P, Retort, as_is_loader

from descanso.orm import (
    AsyncSession,
    Batch,
    Collection,
    OffsetPagination,
    Registry,
    Relationship,
    Session,
    field,
    loader,
    local,
    many,
    remote,
)

T = TypeVar("T")


@dataclass(frozen=True)
class User:
    id: int
    name: str


@dataclass(frozen=True)
class Tag:
    id: int
    name: str


@dataclass(frozen=True)
class Comment:
    id: int
    text: str
    author: User


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    author: User
    tags: list[Tag]
    comments: list[Comment]


# keeps prepared related models as is
MODEL_LOADER = Retort(
    recipe=[
        as_is_loader(P[Article].author),
        as_is_loader(P[Article].tags),
        as_is_loader(P[Article].comments),
        as_is_loader(P[Comment].author),
    ],
)


@dataclass(frozen=True)
class Decoded:
    """Prepared response with records inside a container."""

    data: object
    result_type: object = object

    def complete(self) -> object:
        return MODEL_LOADER.load(self.data, self.result_type)

    def complete_record(self, data: Mapping[str, object], model: type[T]) -> T:
        record: T = MODEL_LOADER.load(data, model)
        return record


def batch(model: type[T], rows: Sequence[Mapping[str, object]]) -> Batch[T]:
    return Batch(model, rows, lambda row: MODEL_LOADER.load(row, model))


class Source:
    """In-memory source of raw rows."""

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
                    "author": {"id": i % 150},
                },
            )

    @many
    def get_articles(self) -> Batch[Article]:
        return batch(Article, self.articles)

    @many
    async def get_articles_async(self) -> Batch[Article]:
        return batch(Article, self.articles)

    @many
    def get_users(self, ids: Sequence[int]) -> Batch[User]:
        return batch(User, [self._users[i] for i in ids])

    @many
    def get_tags(self, ids: Sequence[int]) -> Decoded:
        return Decoded({"data": {"tags": [self._tags[i] for i in ids]}})

    @many
    def get_comments(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 50,
    ) -> Decoded:
        found = [c for i in parent_ids for c in self._comments.get(i, [])]
        return Decoded({
            "results": found[offset:offset + limit],
            "count": len(found),
        })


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
        loaders={
            "parent_id": loader(
                Source.get_comments,
                "parent_ids",
                batch_size=20,
                result=OffsetPagination(
                    limit=50,
                    items=field.results,
                    total=field.count,
                ),
            ),
        },
        properties={
            "author": Relationship(User, local.author.id == remote.id),
        },
    )
    mappers.map_imperatively(
        User,
        loaders={"id": loader(Source.get_users, "ids", batch_size=100)},
    )
    mappers.map_imperatively(
        Tag,
        loaders={
            "id": loader(
                Source.get_tags,
                "ids",
                batch_size=500,
                result=Collection(field.data.tags),
            ),
        },
    )
    mappers.configure()
    return mappers


class OrmBenchmark:
    """Loading relationships of all articles with a sync session."""

    def __init__(self, articles: int) -> None:
        self._session = Session(make_registry(), {Source: Source(articles)})

    def resolve_cold(self) -> list[Article]:
        """Load all related models, the identity map is cleared first."""
        self._session.identity_map.clear()
        return self._session[Source].get_articles()

    def resolve_warm(self) -> list[Article]:
        """Find all models in the identity map filled by previous calls."""
        return self._session[Source].get_articles()


class AsyncOrmBenchmark:
    """Loading relationships of all articles with an async session.

    Calls run in one event loop closed together with the benchmark.
    """

    def __init__(self, articles: int) -> None:
        source = Source(articles)
        self._session = AsyncSession(make_registry(), {Source: source})
        self._loop = asyncio.new_event_loop()

    def __del__(self) -> None:
        self._loop.close()

    def resolve_cold(self) -> list[Article]:
        """Load all related models, the identity map is cleared first."""
        self._session.identity_map.clear()
        return self._loop.run_until_complete(
            self._session[Source].get_articles_async(),
        )
