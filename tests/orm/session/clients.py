"""Descanso clients of the test API: REST and JSON-RPC."""

from descanso import JsonRPCBuilder, RestBuilder
from descanso.fields import EXTRA_RESPONSE_TYPE
from descanso.http.httpx import AsyncHttpxClient, HttpxClient
from descanso.transformers.request import Extra
from ..models import (
    Article,
    CommentsPage,
    Digest,
    Page,
    TagsResponse,
    User,
    model_loader,
)

rest = RestBuilder(response_body_loader=model_loader)
rpc = JsonRPCBuilder(url="rpc", response_body_loader=model_loader)
PAGE_LIMIT = 50


class Api:
    @rest.get("articles")
    def get_articles(self, offset: int = 0, limit: int = 2) -> list[Article]:
        """Return a single page of articles."""

    @rest.get("articles/page")
    def get_article_page(
        self,
        offset: int = 0,
        limit: int = 2,
    ) -> Page[Article]:
        """Return a single page of articles with their number."""

    @rest.get("users")
    def get_users(self, ids: list[int]) -> list[User]:
        """Return users by ids."""

    @rest.get("users")
    def get_users_positionally(self, ids: list[int], /) -> list[User]:
        """Return users by ids passed as a positional-only argument."""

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

    @rest.get("articles")
    def search_articles(
        self,
        method: str = "",
        offset: int = 0,
        limit: int = 2,
    ) -> list[Article]:
        """Method with a parameter named as the resolver parameter."""

    @rest.get(
        "digest",
        Extra(EXTRA_RESPONSE_TYPE, lambda response_type: response_type),
    )
    def get_digest_as(self, response_type: type) -> Digest:
        """Return a digest loaded as the requested type."""

    @rest.get(
        "digest",
        Extra(EXTRA_RESPONSE_TYPE, lambda response_type: response_type),
    )
    def get_digest_like(self, response_type: type) -> object:
        """Return a digest of any type, declared as unmapped."""

    @rest.get("users/count")
    def count_users(self) -> int:
        """Method without mapped models."""


class SyncApi(Api, HttpxClient):
    pass


class AsyncApi(Api, AsyncHttpxClient):
    pass


class Directory(HttpxClient):
    """JSON-RPC client."""

    @rpc("users.get")
    def get_users(self, body: list[int]) -> list[User]:
        """Return users by ids."""
