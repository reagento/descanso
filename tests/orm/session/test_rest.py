"""REST methods as roots and sources of relationships."""

import pytest
from httpx import Client, MockTransport

from descanso import RestBuilder
from descanso.exceptions import ServerError
from descanso.http.httpx import HttpxClient
from descanso.orm import (
    AsyncSession,
    Registry,
    Session,
    UnsupportedModelError,
    loader,
)
from ..database import Database
from ..models import Article, User
from ..rows import make_comment
from ..store import Store
from .clients import Api, AsyncApi, SyncApi
from .connections import BASE_URL, sync_api
from .server import FakeServer


def test_page_with_relationships(
    session: Session,
    db: Database,
    expected_articles: list[Article],
):
    assert session[SyncApi].get_articles() == expected_articles
    assert db.calls == {"articles": 1, "users": 2, "tags": 1, "comments": 1}


@pytest.mark.asyncio
async def test_page_with_relationships_async(
    async_session: AsyncSession,
    db: Database,
    expected_articles: list[Article],
):
    assert await async_session[AsyncApi].get_articles() == expected_articles
    assert db.calls == {"articles": 1, "users": 2, "tags": 1, "comments": 1}


def test_repository_root(
    session: Session,
    db: Database,
    expected_articles: list[Article],
):
    assert session[Store].get_articles() == expected_articles
    assert db.calls == {"articles": 1, "users": 2, "tags": 1, "comments": 1}


def test_failed_page_is_not_cached(session: Session, db: Database):
    db.comments = [make_comment(i, 1, 1) for i in range(60)]
    db.failing_offsets = {50}

    with pytest.raises(ServerError):
        session[SyncApi].get_articles()
    result = session[SyncApi].get_articles()

    assert len(result[0].comments) == 60


def test_positional_only_keys(db: Database):
    mappers = Registry()
    mappers.map_imperatively(
        User,
        loaders={"id": loader(Api.get_users_positionally, "ids")},
    )
    mappers.configure()
    session = Session(mappers, {SyncApi: sync_api(db)})

    assert session.get(User, 1) == User(1, "user1")


class RawApi(HttpxClient):
    @RestBuilder().get("articles")
    def get_articles(self, offset: int = 0, limit: int = 2) -> list[Article]:
        """Method without a response body loader."""


def test_root_without_model_loader(db: Database, mappers: Registry):
    http = Client(transport=MockTransport(FakeServer(db).handle))
    session = Session(mappers, {RawApi: RawApi(BASE_URL, http)})

    with pytest.raises(UnsupportedModelError):
        session[RawApi].get_articles()

    assert db.calls == {"articles": 1}
