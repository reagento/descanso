"""Models of the test domain and a compatible model loader."""

from dataclasses import dataclass
from typing import Generic, TypeVar

from adaptix import P, Retort, as_is_loader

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
class PostMetadata:
    language: str
    author: User


@dataclass(frozen=True)
class Post:
    id: int
    metadata: PostMetadata


@dataclass(frozen=True)
class Review:
    id: int
    author: User
    first_author: User


@dataclass(frozen=True)
class Invite:
    id: int
    inviter: User
    invitees: list[User]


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



# compatible loader keeps prepared related models as is
model_loader = Retort(
    recipe=[
        as_is_loader(P[Article].author),
        as_is_loader(P[Article].tags),
        as_is_loader(P[Article].comments),
        as_is_loader(P[Comment].author),
        as_is_loader(P[Digest].featured),
        as_is_loader(P[PostMetadata].author),
        as_is_loader(P[Review].author),
        as_is_loader(P[Review].first_author),
        as_is_loader(P[Invite].inviter),
        as_is_loader(P[Invite].invitees),
    ],
)
