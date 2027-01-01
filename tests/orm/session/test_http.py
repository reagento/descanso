"""Sessions over Descanso REST and JSON-RPC clients."""

import pytest
from httpx import Client, MockTransport

from descanso import ServerError
from descanso.orm import Registry
from ..database import Database
from ..models import Article, Tag, TagList, TagsResponse, User
from ..repository import Repository
from ..rows import make_article, make_user
from .clients import (
    ApiSession,
    AsyncApi,
    AsyncApiSession,
    Directory,
    DirectorySession,
    MixedSession,
    SearchDirectorySession,
    SyncApi,
)
from .connections import BASE_URL, async_api, directory, sync_api
from .server import FakeServer


@pytest.fixture
def api_session(mappers: Registry, db: Database) -> ApiSession:
    return ApiSession(mappers, {SyncApi: sync_api(db)})


def test_rest(
    api_session: ApiSession,
    db: Database,
    expected_articles: list[Article],
):
    assert api_session.articles() == expected_articles
    assert db.calls == {"articles": 1, "users": 2, "tags": 1, "comments": 1}


@pytest.mark.asyncio
async def test_rest_async(
    mappers: Registry,
    db: Database,
    expected_articles: list[Article],
):
    session = AsyncApiSession(mappers, {AsyncApi: async_api(db)})

    assert await session.articles() == expected_articles
    assert db.calls == {"articles": 1, "users": 2, "tags": 1, "comments": 1}


def test_page_with_metadata(api_session: ApiSession):
    page = api_session.article_pages()

    assert page.count == 3
    assert page.results[0].author == User(1, "user1")


def test_direct_call_without_session(db: Database):
    client = sync_api(db)

    assert client.get_tags(ids=[1]) == TagsResponse(TagList([Tag(1, "tag1")]))


def test_jsonrpc_source(
    mappers: Registry,
    db: Database,
    expected_articles: list[Article],
):
    clients = {SyncApi: sync_api(db), Directory: directory(db)}
    session = DirectorySession(mappers, clients)

    assert session.articles() == expected_articles
    assert session.users(body=[2]) == [User(2, "user2")]


def test_jsonrpc_filters_in_one_object(
    mappers: Registry,
    db: Database,
    expected_articles: list[Article],
):
    server = FakeServer(db)
    http = Client(transport=MockTransport(server.handle))
    clients = {SyncApi: sync_api(db), Directory: Directory(BASE_URL, http)}
    session = SearchDirectorySession(mappers, clients)

    assert session.articles() == expected_articles
    page = session.users(ids=[1, 2], offset=1)

    assert page.results == [User(2, "user2")]
    assert server.rpc_params == [
        {"ids": [1, 2], "offset": 0, "limit": 1},
        {"ids": [1, 2], "offset": 1, "limit": 1},
        {"ids": [3], "offset": 0, "limit": 1},
        {"ids": [1, 2], "offset": 1, "limit": 1},
    ]


def test_descanso_and_repository(
    mappers: Registry,
    db: Database,
    expected_articles: list[Article],
):
    clients = {SyncApi: sync_api(db), Repository: Repository(db)}
    session = MixedSession(mappers, clients)

    assert session.articles() == expected_articles


@pytest.fixture
def one_author_db(db: Database) -> Database:
    """Two articles of one author, the first request is unavailable."""
    db.articles = [make_article(1, author_id=7), make_article(2, author_id=7)]
    db.users = [make_user(7)]
    db.comments = []
    db.unavailable["articles"] = 1
    return db


def test_root_is_repeated(mappers: Registry, one_author_db: Database):
    session = ApiSession(mappers, {SyncApi: sync_api(one_author_db)})

    first, second = session.articles()

    assert first.author is second.author
    assert one_author_db.calls == {
        "articles unavailable": 1,
        "articles": 1,
        "users": 1,
        "comments": 1,
    }


@pytest.mark.asyncio
async def test_root_is_repeated_async(
    mappers: Registry,
    one_author_db: Database,
):
    session = AsyncApiSession(mappers, {AsyncApi: async_api(one_author_db)})

    first, second = await session.articles()

    assert first.author is second.author
    assert one_author_db.calls["articles"] == 1


def test_failed_relationship_does_not_repeat_root(
    api_session: ApiSession,
    db: Database,
):
    db.unavailable["users"] = 1

    with pytest.raises(ServerError):
        api_session.articles()

    assert db.calls["articles"] == 1
    assert api_session.identity_map.find(User, 1) is None
