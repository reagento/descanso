"""Models of the test domain."""

from dataclasses import dataclass, field


@dataclass
class User:
    id: int
    name: str
    email: str = field(default="", compare=False)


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
class PostMetadata:
    language: str
    author_id: int
    author: User | None = None


@dataclass
class Post:
    id: int
    metadata: PostMetadata


@dataclass
class Review:
    id: int
    author_id: int
    author: User
    first_author: User


@dataclass
class Invite:
    id: int
    inviter_id: int
    email: str
    inviter: User
    invitees: list[User]


@dataclass
class ArticlePage:
    results: list[Article]
    count: int


@dataclass
class TagList:
    tags: list[Tag]


@dataclass
class TagsResponse:
    data: TagList


@dataclass
class CommentList:
    comments: list[Comment]


@dataclass
class Meta:
    total: int


@dataclass
class CommentsPage:
    data: CommentList
    meta: Meta
