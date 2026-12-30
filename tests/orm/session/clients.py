"""Descanso clients of the test API and sessions over them."""

from descanso import JsonRPCBuilder, RestBuilder
from descanso.http.httpx import AsyncHttpxClient, HttpxClient
from descanso.orm import AsyncSession, Session, field, source
from descanso.retry import RetryUnavailable
from ..mapping import retort
from ..models import (
    Article,
    ArticlePage,
    Comment,
    CommentsPage,
    Tag,
    TagsResponse,
    User,
)
from ..repository import Repository
from ..sources import ARTICLE_PAGES, COMMENT_PAGES

rest = RestBuilder(response_body_loader=retort)
retrying = rest.with_params(middleware=[RetryUnavailable(2)])
rpc = JsonRPCBuilder(url="rpc", response_body_loader=retort)


class Api:
    @retrying.get("articles")
    def get_articles(self, offset: int = 0, limit: int = 2) -> list[Article]:
        """Return a page of articles, repeat if it is unavailable."""

    @rest.get("articles/page")
    def get_article_page(
        self,
        offset: int = 0,
        limit: int = 2,
    ) -> ArticlePage:
        """Return a page of articles with their number."""

    @rest.get("users")
    def get_users(self, ids: list[int]) -> list[User]:
        """Return users by ids."""

    @rest.get("tags")
    def get_tags(self, ids: list[int]) -> TagsResponse:
        """Return tags by ids inside a nested object."""

    @rest.get("comments")
    def get_comments(
        self,
        parent_ids: list[int],
        offset: int = 0,
        limit: int = 50,
    ) -> CommentsPage:
        """Return a page of comments of articles."""


class SyncApi(Api, HttpxClient):
    pass


class AsyncApi(Api, AsyncHttpxClient):
    pass


class Directory(HttpxClient):
    """JSON-RPC client."""

    @rpc("users.get")
    def get_users(self, body: list[int]) -> list[User]:
        """Return users by ids."""


class ArticleSources:
    """Sources of articles and their related models over the API."""

    articles = source(Api.get_articles, model=Article)
    article_pages = source(
        Api.get_article_page,
        model=Article,
        path=field.results,
        pagination=ARTICLE_PAGES,
    )
    tags = source(
        Api.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
        batch_size=500,
    )
    comments = source(
        Api.get_comments,
        model=Comment,
        path=field.data.comments,
        by={"parent_id": "parent_ids"},
        batch_size=20,
        pagination=COMMENT_PAGES,
    )


class ApiSources(ArticleSources):
    users = source(
        Api.get_users,
        model=User,
        by={"id": "ids"},
        batch_size=100,
    )


class ApiSession(ApiSources, Session):
    pass


class AsyncApiSession(ApiSources, AsyncSession):
    pass


class DirectorySession(ArticleSources, Session):
    """Users are loaded with JSON-RPC."""

    users = source(Directory.get_users, model=User, by={"id": "body"})


class MixedSession(ApiSources, Session):
    """Comments are read by the repository."""

    comments = source(
        Repository.get_comments,
        model=Comment,
        path=field.data.comments,
        by={"parent_id": "parent_ids"},
        pagination=COMMENT_PAGES,
    )
