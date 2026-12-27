import pytest
from adaptix import Retort
from httpx import AsyncClient, Client, MockTransport

from descanso.exceptions import ServerError
from descanso.http.httpx import HttpxClient
from descanso.orm import (
    IncompletePageError,
    MissingRelatedError,
    OrmRestBuilder,
)
from descanso.transformers.request import Header
from .api import (
    Article,
    AsyncApi,
    Comment,
    CommentList,
    CommentsPage,
    Digest,
    FakeServer,
    Meta,
    Page,
    SyncApi,
    Tag,
    Tree,
    User,
    make_article,
    make_comment,
    make_tag,
    make_user,
    mappers,
)


@pytest.fixture
def server() -> FakeServer:
    return FakeServer(
        articles=[
            make_article(1, author_id=1, tag_ids=[3, 1, 3]),
            make_article(2, author_id=2),
            make_article(3, author_id=1),
        ],
        users=[make_user(i) for i in (1, 2, 3)],
        tags=[make_tag(i) for i in (1, 3)],
        comments=[
            make_comment(10, parent_id=1, author_id=3),
            make_comment(11, parent_id=1, author_id=1),
        ],
    )


def sync_client_for(server: FakeServer) -> SyncApi:
    session = Client(transport=MockTransport(server.handle))
    return SyncApi(base_url="http://test/", session=session)


def async_client_for(server: FakeServer) -> AsyncApi:
    session = AsyncClient(transport=MockTransport(server.handle))
    return AsyncApi(base_url="http://test/", session=session)


@pytest.fixture
def client(server: FakeServer) -> SyncApi:
    return sync_client_for(server)


@pytest.fixture
def async_client(server: FakeServer) -> AsyncApi:
    return async_client_for(server)


@pytest.fixture
def batch_server() -> FakeServer:
    # 45 articles in batches of 20, 20 and 5 with 123, 17 and 64 comments,
    # 50 comments per page. Articles are written by user 1, other 134 users
    # are loaded with comments, 100 users per request.
    comments_per_batch = {1: 123, 21: 17, 41: 64}
    return FakeServer(
        articles=[make_article(i) for i in range(1, 46)],
        users=[make_user(i) for i in range(1, 136)],
        comments=[
            make_comment(1000 * first + i, first, (1000 * first + i) % 135 + 1)
            for first, count in comments_per_batch.items()
            for i in range(count)
        ],
    )



@pytest.fixture
def first_page() -> Page[Article]:
    return Page(
        count=3,
        results=[
            Article(
                id=1,
                title="article1",
                author=User(1, "user1"),
                tags=[Tag(3, "tag3"), Tag(1, "tag1"), Tag(3, "tag3")],
                comments=[
                    Comment(10, 1, "comment10", User(3, "user3")),
                    Comment(11, 1, "comment11", User(1, "user1")),
                ],
            ),
            Article(
                id=2,
                title="article2",
                author=User(2, "user2"),
                tags=[],
                comments=[],
            ),
        ],
    )


def test_page_with_relationships(
    client: SyncApi,
    server: FakeServer,
    first_page: Page[Article],
):
    assert client.get_articles() == first_page
    assert server.requests == {
        "articles": 1, "users": 2, "tags": 1, "comments": 1,
    }


@pytest.mark.asyncio
async def test_page_with_relationships_async(
    async_client: AsyncApi,
    server: FakeServer,
    first_page: Page[Article],
):
    assert await async_client.get_articles() == first_page
    assert server.requests == {
        "articles": 1, "users": 2, "tags": 1, "comments": 1,
    }


def test_same_entity_is_reused(client: SyncApi):
    first = client.get_articles().results[0]
    second = client.get_articles().results[0]

    assert first is second
    assert first.author is first.comments[1].author


def test_identity_map_prevents_repeated_requests(
    client: SyncApi,
    server: FakeServer,
):
    client.get_articles(offset=0)
    client.get_articles(offset=0)

    assert server.requests == {
        "articles": 2, "users": 2, "tags": 1, "comments": 1,
    }


def test_clear_identity_map(client: SyncApi, server: FakeServer):
    client.get_articles()
    client.identity_map.clear()
    client.get_articles()

    assert server.requests == {
        "articles": 2, "users": 4, "tags": 2, "comments": 2,
    }


def test_all_root_pages(client: SyncApi, server: FakeServer):
    result = client.get_all_articles()

    assert [article.id for article in result] == [1, 2, 3]
    assert result[2].author is result[0].author
    assert server.requests["articles"] == 2


@pytest.mark.asyncio
async def test_all_root_pages_async(async_client: AsyncApi):
    result = await async_client.get_all_articles()

    assert [article.id for article in result] == [1, 2, 3]


def test_method_without_mapped_models(client: SyncApi):
    assert client.count_users() == 3


def test_missing_related(client: SyncApi, server: FakeServer):
    server.users = []

    with pytest.raises(MissingRelatedError):
        client.get_articles()


def test_failed_call_is_not_cached(client: SyncApi, server: FakeServer):
    # article 1 is complete, article 2 lacks its author
    users = server.users
    server.users = [users[0], users[2]]
    with pytest.raises(MissingRelatedError):
        client.get_articles()
    server.users = users
    server.articles[0]["title"] = "updated"

    assert client.get_articles().results[0].title == "updated"


def test_keyed_loader_as_attribute(client: SyncApi, server: FakeServer):
    result = client.all_users([3, 1, 3, 2])

    assert sorted(user.id for user in result) == [1, 2, 3]
    assert server.requests == {"users": 2}


def test_positional_only_keys(client: SyncApi):
    result = client.all_users_positionally([1])

    assert result == [User(1, "user1")]


def test_nullable_result(client: SyncApi, server: FakeServer):
    server.digest = {"id": 1, "featured": [{"id": 3}]}

    assert client.find_digest() == Digest(1, [Tag(3, "tag3")])


def test_nullable_result_is_none(client: SyncApi):
    assert client.find_digest() is None


def test_recursive_unmapped_result(client: SyncApi):
    assert client.get_tree() == Tree([Tree([])])


def test_recursive_result_with_mapped_models(client: SyncApi):
    with pytest.raises(TypeError):
        client.get_folders()


def test_batches_and_pages(batch_server: FakeServer):
    articles = sync_client_for(batch_server).get_articles(limit=45).results

    assert [len(article.comments) for article in articles[::20]] == [
        123, 17, 64,
    ]
    assert batch_server.requests == {
        "articles": 1, "comments": 6, "users": 1 + 2,
    }


@pytest.mark.asyncio
async def test_batches_and_pages_async(batch_server: FakeServer):
    client = async_client_for(batch_server)
    articles = (await client.get_articles(limit=45)).results

    assert [len(article.comments) for article in articles[::20]] == [
        123, 17, 64,
    ]
    assert batch_server.requests == {
        "articles": 1, "comments": 6, "users": 1 + 2,
    }


def test_request_count_table():
    # 100 articles by 35 authors with 750 tags, a comment per article
    # by 80 authors, 20 of them are authors of articles
    server = FakeServer(
        articles=[
            make_article(
                i,
                author_id=i % 35 + 1,
                tag_ids=range(i * 15 // 2, min(i * 15 // 2 + 10, 750)),
            )
            for i in range(100)
        ],
        users=[make_user(i) for i in range(1, 96)],
        tags=[make_tag(i) for i in range(750)],
        comments=[make_comment(i, i, i % 80 + 16) for i in range(100)],
    )

    sync_client_for(server).get_articles(limit=100)

    assert server.requests == {
        "articles": 1, "users": 1 + 1, "tags": 2, "comments": 5,
    }


def test_failed_page_is_not_cached(client: SyncApi, server: FakeServer):
    server.comments = [make_comment(i, 1, 1) for i in range(60)]
    server.failing_offsets = {50}

    with pytest.raises(ServerError):
        client.get_articles()
    result = client.get_articles()

    assert len(result.results[0].comments) == 60


@pytest.mark.asyncio
async def test_failed_page_is_not_cached_async(
    async_client: AsyncApi,
    server: FakeServer,
):
    server.comments = [make_comment(i, 1, 1) for i in range(60)]
    server.failing_offsets = {50}

    with pytest.raises(ServerError):
        await async_client.get_articles()
    result = await async_client.get_articles()

    assert len(result.results[0].comments) == 60


def test_page_shorter_than_limit(client: SyncApi, server: FakeServer):
    server.comments = [make_comment(i, 1, 1) for i in range(60)]
    server.max_page_size = 30

    result = client.get_articles()

    assert len(result.results[0].comments) == 60
    assert server.requests["comments"] == 2


def test_direct_call_keeps_container(client: SyncApi):
    result = client.get_comments(parent_ids=[1])

    assert result == CommentsPage(
        data=CommentList([
            Comment(10, 1, "comment10", User(3, "user3")),
            Comment(11, 1, "comment11", User(1, "user1")),
        ]),
        meta=Meta(total=2),
    )


def test_array_of_short_objects(client: SyncApi, server: FakeServer):
    server.digest = {"id": 1, "featured": [{"id": 3}, {"id": 1}]}

    assert client.get_digest() == Digest(1, [Tag(3, "tag3"), Tag(1, "tag1")])


def test_page_shorter_than_total(client: SyncApi, server: FakeServer):
    server.overstated_total = 1

    with pytest.raises(IncompletePageError):
        client.get_all_articles()


def test_repeated_page(client: SyncApi, server: FakeServer):
    server.max_requests = 1

    with pytest.raises(IncompletePageError):
        client.all_users_endlessly([1])


def test_options(client: SyncApi, server: FakeServer):
    get_localized = client.get_articles.options(
        Header("Accept-Language", "ru"),
    )

    assert get_localized().results[0].tags == [
        Tag(3, "tag3"), Tag(1, "tag1"), Tag(3, "tag3"),
    ]
    client.get_articles()

    assert server.languages[0] == "ru"
    assert server.languages[-1] is None


def test_options_without_mapped_models(client: SyncApi, server: FakeServer):
    count = client.count_users.options(Header("Accept-Language", "ru"))()

    assert count == 3
    assert server.languages == ["ru"]


@pytest.mark.asyncio
async def test_options_async(async_client: AsyncApi, server: FakeServer):
    get_localized = async_client.get_articles.options(
        Header("Accept-Language", "ru"),
    )

    await get_localized()

    assert server.languages[0] == "ru"


def test_options_as_decorator_transformers(server: FakeServer):
    rest = OrmRestBuilder(
        Header("Accept-Language", "en"),
        registry=mappers,
        response_body_loader=Retort(),
    )

    class LocalizedApi(HttpxClient):
        @rest.get("users/count", Header("Accept-Language", "ru"))
        def count_in_russian(self) -> int:
            """Count users with a header in the decorator."""

        @rest.get("users/count")
        def count_users(self) -> int:
            """Count users."""

    session = Client(transport=MockTransport(server.handle))
    client = LocalizedApi(base_url="http://test/", session=session)
    client.count_in_russian()
    client.count_users.options(Header("Accept-Language", "ru"))()

    assert server.languages[0] == server.languages[1]
