import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from functools import cached_property
from typing import Generic, TypeVar

from adaptix import Retort
from httpx import QueryParams, Request, Response

from descanso.http.httpx import AsyncHttpxClient, HttpxClient
from descanso.orm import (
    Collection,
    IdentityMap,
    Loader,
    Mapper,
    OffsetPagination,
    OrmRestBuilder,
    Result,
    ResultPage,
    field,
    loader,
    registry,
    relationship,
)

T = TypeVar("T")
JsonObject = dict[str, object]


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
    parent_id: int
    text: str
    author: User


@dataclass(frozen=True)
class Article:
    id: int
    title: str
    author: User
    tags: list[Tag]
    comments: list[Comment]


@dataclass(frozen=True)
class Digest:
    id: int
    featured: list[Tag]


@dataclass(frozen=True)
class Tree:
    children: list["Tree"]


@dataclass(frozen=True)
class Folder:
    article: Article
    children: list["Folder"]


@dataclass(frozen=True)
class Page(Generic[T]):
    count: int
    results: list[T]


@dataclass(frozen=True)
class TagList:
    tags: list[Tag]


@dataclass(frozen=True)
class TagsResponse:
    data: TagList


@dataclass(frozen=True)
class CommentList:
    comments: list[Comment]


@dataclass(frozen=True)
class Meta:
    total: int


@dataclass(frozen=True)
class CommentsPage:
    data: CommentList
    meta: Meta


class EndlessResult(Result):
    """Broken pagination which always requests the same page."""

    def first_params(self) -> Mapping[str, object]:
        return {}

    def extract(
        self,
        response: object,
        params: Mapping[str, object],
    ) -> ResultPage:
        return ResultPage([], {})

    def items_type(self, response_type: object) -> object:
        return response_type


mappers = registry()
rest = OrmRestBuilder(registry=mappers, response_body_loader=Retort())
PAGE_LIMIT = 50


class Api:
    @cached_property
    def identity_map(self) -> IdentityMap:
        return IdentityMap()

    @rest.get("articles")
    def get_articles(self, offset: int = 0, limit: int = 2) -> Page[Article]:
        """Return a single page of articles."""

    get_all_articles: Loader[[], Article] = loader(
        get_articles,
        result=OffsetPagination(
            limit=2,
            items=field.results,
            total=field.count,
        ),
    )

    @rest.get("users")
    def get_users(self, ids: list[int]) -> list[User]:
        """Return users by ids."""

    all_users = loader(get_users, "ids", batch_size=2)

    @rest.get("users")
    def get_users_positionally(self, ids: list[int], /) -> list[User]:
        """Return users by ids passed as a positional-only argument."""

    all_users_positionally = loader(get_users_positionally, "ids")
    all_users_endlessly: Loader[[list[int]], User] = loader(
        get_users,
        "ids",
        result=EndlessResult(),
    )

    @rest.get("tags")
    def get_tags(self, ids: list[int]) -> TagsResponse:
        """Return tags by ids inside a nested object."""

    @rest.get("comments")
    def get_comments(
        self,
        parent_ids: list[int],
        offset: int = 0,
        limit: int = PAGE_LIMIT,
    ) -> CommentsPage:
        """Return a page of comments for articles."""

    @rest.get("digest")
    def get_digest(self) -> Digest:
        """Return a single object with short representations of tags."""

    @rest.get("digest")
    def find_digest(self) -> Digest | None:
        """Return a digest if it exists."""

    @rest.get("tree")
    def get_tree(self) -> Tree:
        """Method with a recursive unmapped result."""

    @rest.get("folders")
    def get_folders(self) -> list[Folder]:
        """Method with a recursive result containing mapped models."""

    @rest.get("users/count")
    def count_users(self) -> int:
        """Method without mapped models."""


class SyncApi(Api, HttpxClient):
    pass


class AsyncApi(Api, AsyncHttpxClient):
    pass


users: Mapper = mappers.map_imperatively(
    User,
    loaders={"id": loader(Api.get_users, "ids", batch_size=100)},
)
tags: Mapper = mappers.map_imperatively(
    Tag,
    loaders={
        "id": loader(
            Api.get_tags,
            "ids",
            batch_size=500,
            result=Collection(field.data.tags),
        ),
    },
)
comments: Mapper = mappers.map_imperatively(
    Comment,
    loaders={
        "parent_id": loader(
            Api.get_comments,
            "parent_ids",
            batch_size=20,
            result=OffsetPagination(
                limit=PAGE_LIMIT,
                items=field.data.comments,
                total=field.meta.total,
            ),
        ),
    },
    properties={
        "author": relationship(
            User,
            primaryjoin=lambda: comments.c.author.id == users.c.id,
        ),
    },
)
articles: Mapper = mappers.map_imperatively(
    Article,
    properties={
        "author": relationship(
            User,
            primaryjoin=lambda: articles.c.author_id == users.c.id,
        ),
        "tags": relationship(
            Tag,
            primaryjoin=lambda: tags.c.id.in_(articles.c.tag_ids),
        ),
        "comments": relationship(
            Comment,
            primaryjoin=lambda: articles.c.id == comments.c.parent_id,
        ),
    },
)
digests: Mapper = mappers.map_imperatively(
    Digest,
    properties={
        "featured": relationship(
            Tag,
            primaryjoin=lambda: tags.c.id.in_(digests.c.featured.each().id),
        ),
    },
)
mappers.configure()


@dataclass
class FakeServer:
    """In-memory API which counts requests by path."""

    articles: list[JsonObject] = dataclass_field(default_factory=list)
    users: list[JsonObject] = dataclass_field(default_factory=list)
    tags: list[JsonObject] = dataclass_field(default_factory=list)
    comments: list[JsonObject] = dataclass_field(default_factory=list)
    digest: JsonObject = dataclass_field(default_factory=dict)
    failing_offsets: set[int] = dataclass_field(default_factory=set)
    overstated_total: int = 0
    max_page_size: int = 1000
    max_requests: int = 1000
    requests: Counter[str] = dataclass_field(default_factory=Counter)
    languages: list[str | None] = dataclass_field(default_factory=list)

    def handle(self, request: Request) -> Response:
        path = request.url.path.strip("/")
        self.requests[path] += 1
        self.languages.append(request.headers.get("Accept-Language"))
        if self.requests.total() > self.max_requests:
            message = "Too many requests"
            raise AssertionError(message)
        params = request.url.params
        if path in ("articles", "comments"):
            return self._page(path, params)
        bodies: dict[str, object] = {
            "users": _by_keys(self.users, params),
            "tags": {"data": {"tags": _by_keys(self.tags, params)}},
            "digest": self.digest or None,
            "tree": {"children": [{"children": []}]},
            "users/count": len(self.users),
        }
        return Response(200, content=json.dumps(bodies[path]))

    def _page(self, path: str, params: QueryParams) -> Response:
        offset = int(params["offset"])
        if offset in self.failing_offsets:
            self.failing_offsets.remove(offset)
            return Response(500)
        limit = min(int(params["limit"]), self.max_page_size)
        if path == "articles":
            items = self.articles
        else:
            parent_ids = {int(key) for key in params.get_list("parent_ids")}
            items = [c for c in self.comments if c["parent_id"] in parent_ids]
        total = len(items) + self.overstated_total
        page = items[offset:offset + limit]
        if path == "articles":
            return Response(200, json={"count": total, "results": page})
        return Response(
            200,
            json={"data": {"comments": page}, "meta": {"total": total}},
        )

def _by_keys(
    items: Sequence[JsonObject],
    params: QueryParams,
) -> list[JsonObject]:
    wanted = {int(value) for value in params.get_list("ids")}
    return [item for item in items if item["id"] in wanted]


def make_user(user_id: int) -> JsonObject:
    return {"id": user_id, "name": f"user{user_id}"}


def make_tag(tag_id: int) -> JsonObject:
    return {"id": tag_id, "name": f"tag{tag_id}"}


def make_article(
    article_id: int,
    author_id: int = 1,
    tag_ids: Sequence[int] = (),
) -> JsonObject:
    return {
        "id": article_id,
        "title": f"article{article_id}",
        "author_id": author_id,
        "tag_ids": list(tag_ids),
    }


def make_comment(
    comment_id: int,
    parent_id: int,
    author_id: int,
) -> JsonObject:
    return {
        "id": comment_id,
        "parent_id": parent_id,
        "text": f"comment{comment_id}",
        "author": {"id": author_id},
    }
