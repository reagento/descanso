"""Sessions calling methods which repeat unavailable requests."""

import pytest
from httpx import AsyncClient, Client, MockTransport

from descanso import RestBuilder, ServerError
from descanso.http.httpx import AsyncHttpxClient, HttpxClient
from descanso.orm import AsyncSession, Registry, Session
from descanso.retry import AsyncRetryUnavailable, RetryUnavailable
from ..database import Database
from ..models import Article, User, model_loader
from ..rows import make_article, make_user
from ..store import Store
from .clients import AsyncApi, SyncApi
from .connections import BASE_URL, async_api, sync_api
from .server import FakeServer

retrying = RestBuilder(
    response_body_loader=model_loader,
    exchange_middleware=[RetryUnavailable(2)],
)
async_retrying = RestBuilder(
    response_body_loader=model_loader,
    exchange_middleware=[AsyncRetryUnavailable(2)],
)


class RetryingApi(HttpxClient):
    @retrying.get("articles")
    def get_articles(self, offset: int = 0, limit: int = 2) -> list[Article]:
        """Return a page of articles, repeat if it is unavailable."""


class AsyncRetryingApi(AsyncHttpxClient):
    @async_retrying.get("articles")
    async def get_articles(
        self,
        offset: int = 0,
        limit: int = 2,
    ) -> list[Article]:
        """Return a page of articles, repeat if it is unavailable."""


def make_session(db: Database, mappers: Registry) -> Session:
    http = Client(transport=MockTransport(FakeServer(db).handle))
    return Session(
        mappers,
        {
            RetryingApi: RetryingApi(BASE_URL, http),
            SyncApi: sync_api(db),
            Store: Store(db),
        },
    )


@pytest.fixture
def one_author_db(db: Database) -> Database:
    """Two articles of one author without comments and tags."""
    db.articles = [make_article(1, author_id=7), make_article(2, author_id=7)]
    db.users = [make_user(7)]
    db.comments = []
    db.unavailable["articles"] = 1
    return db


def test_root_is_repeated(one_author_db: Database, mappers: Registry):
    session = make_session(one_author_db, mappers)

    first, second = session[RetryingApi].get_articles()

    assert first.author is second.author
    assert one_author_db.calls == {
        "articles unavailable": 1,
        "articles": 1,
        "users": 1,
        "comments": 1,
    }


def test_failed_relationship_does_not_repeat_root(
    db: Database,
    mappers: Registry,
):
    db.unavailable["users"] = 1
    session = make_session(db, mappers)

    with pytest.raises(ServerError):
        session[RetryingApi].get_articles()

    assert db.calls["articles"] == 1
    assert session.identity_map.find(User, 1) is None


@pytest.mark.asyncio
async def test_async_root_is_repeated(
    one_author_db: Database,
    mappers: Registry,
):
    db = one_author_db
    http = AsyncClient(transport=MockTransport(FakeServer(db).handle))
    session = AsyncSession(
        mappers,
        {
            AsyncRetryingApi: AsyncRetryingApi(BASE_URL, http),
            AsyncApi: async_api(db),
            Store: Store(db),
        },
    )

    first, second = await session[AsyncRetryingApi].get_articles()

    assert first.author is second.author
    assert db.calls == {
        "articles unavailable": 1,
        "articles": 1,
        "users": 1,
        "comments": 1,
    }
