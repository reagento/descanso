"""Calls of sources of sessions over the repository."""

from collections.abc import Sequence

import pytest
from adaptix import Omitted

from descanso.orm import (
    MissingRelatedError,
    MissingSourceError,
    OneResultError,
    PrimaryKeySourceError,
    Registry,
    Session,
    UnexpectedDataError,
    source,
)
from ..database import Database, DatabaseError
from ..mapping import retort
from ..models import (
    Article,
    Invite,
    Post,
    PostMetadata,
    Review,
    Tag,
    User,
)
from ..repository import Repository
from ..rows import make_article, make_comment, make_tag, make_user
from ..sources import AsyncRepositorySession, RepositorySession


def test_call(
    session: RepositorySession,
    db: Database,
    expected_articles: list[Article],
):
    assert session.articles() == expected_articles
    assert db.calls == {"articles": 1, "users": 2, "tags": 1, "comments": 1}


def test_related_models_are_shared(session: RepositorySession):
    first, second = session.articles(limit=3)[::2]

    assert first.author is second.author
    assert first.author is first.comments[1].author
    assert first.tags[0] is first.tags[2]


def test_call_keeps_response(session: RepositorySession):
    page = session.article_pages()

    assert page.count == 3
    assert [article.id for article in page.results] == [1, 2]
    assert page.results[0].author == User(1, "user1")


def test_all(session: RepositorySession, db: Database):
    articles = session.article_pages.all()

    assert [article.id for article in articles] == [1, 2, 3]
    assert articles[0].author is articles[2].author
    assert db.calls["articles/page"] == 2
    assert db.calls["users"] == 2


def test_one(session: RepositorySession):
    assert session.users.one(ids=[2]) == User(2, "user2")


@pytest.mark.parametrize("ids", [[], [1, 2]], ids=["none", "two"])
def test_one_of_other_number(session: RepositorySession, ids: list[int]):
    with pytest.raises(OneResultError) as error:
        session.users.one(ids=ids)

    assert error.value.count == len(ids)


def test_iterate_is_lazy(session: RepositorySession, db: Database):
    articles = session.article_pages.iterate()

    assert next(articles).id == 1
    assert db.calls["articles/page"] == 1
    assert [article.id for article in articles] == [2, 3]
    assert db.calls["articles/page"] == 2


def test_pages(session: RepositorySession):
    pages = list(session.article_pages.pages())

    assert [len(page.results) for page in pages] == [2, 1]
    assert pages[0].results[0].author is pages[1].results[0].author


def test_get(session: RepositorySession, db: Database):
    articles = session.articles()

    assert session.get(User, 1) is articles[0].author
    assert session.get(User, 3) is articles[0].comments[0].author
    assert db.calls["users"] == 2


def test_get_unknown(session: RepositorySession, db: Database):
    user = session.get(User, 3)

    assert user == User(3, "user3")
    assert session.get(User, 3) is user
    assert db.calls == {"users": 1}


def test_get_missing(session: RepositorySession):
    assert session.get(User, 100) is None


def test_get_without_source(session: RepositorySession):
    with pytest.raises(PrimaryKeySourceError) as error:
        session.get(Post, 1)

    assert error.value.model is Post


def test_populate_nested_path(session: RepositorySession, db: Database):
    row = {"id": 1, "metadata": {"author_id": 2, "language": "ru"}}
    post = retort.load(row, Post)

    result = session.populate([post])

    assert result == [Post(1, PostMetadata("ru", 2, User(2, "user2")))]
    assert db.calls == {"users": 1}


def test_populate_returns_known_models(session: RepositorySession):
    articles = session.articles()
    copy = retort.load(make_article(1, author_id=1), Article)

    assert session.populate(copy) is articles[0]


def test_sources_with_common_primary_key(session: RepositorySession):
    row = {"id": 1, "inviter_id": 1, "email": "user1@test"}

    invite = session.populate(retort.load(row, Invite))

    assert invite.invitees == [User(1, "user1")]
    assert invite.inviter is invite.invitees[0]


def test_relationships_with_one_condition(session: RepositorySession):
    review = session.populate(retort.load({"id": 1, "author_id": 2}, Review))

    assert review.author is review.first_author


def test_missing_related(session: RepositorySession, db: Database):
    db.users = []

    with pytest.raises(MissingRelatedError) as error:
        session.articles()

    assert (error.value.model, error.value.value) == (User, 1)


def test_failed_call_is_not_cached(session: RepositorySession, db: Database):
    # article 1 is complete, article 2 lacks its author
    users = db.users
    db.users = [users[0], users[2]]
    with pytest.raises(MissingRelatedError):
        session.articles()
    db.users = users
    db.articles[0]["title"] = "updated"

    assert session.articles()[0].title == "updated"


def test_clear(session: RepositorySession, db: Database):
    session.articles()
    session.identity_map.clear()
    session.articles()

    assert db.calls == {"articles": 2, "users": 4, "tags": 2, "comments": 2}


def test_sessions_are_isolated(mappers: Registry, repository: Repository):
    first, second = (
        RepositorySession(mappers, {Repository: repository}) for _ in range(2)
    )

    article = first.articles()[0]

    assert article == second.articles()[0]
    assert article is not second.articles()[0]


@pytest.fixture
def batch_db(db: Database) -> Database:
    # 45 articles in batches of 20, 20 and 5 with 123, 17 and 64 comments,
    # 50 comments per page. Articles are written by user 1, other 134 users
    # are loaded with comments, 100 users per request.
    comments_per_batch = {1: 123, 21: 17, 41: 64}
    db.articles = [make_article(i) for i in range(1, 46)]
    db.users = [make_user(i) for i in range(1, 136)]
    db.comments = [
        make_comment(1000 * first + i, first, (1000 * first + i) % 135 + 1)
        for first, count in comments_per_batch.items()
        for i in range(count)
    ]
    return db


def test_batches_and_pages(session: RepositorySession, batch_db: Database):
    articles = session.articles(limit=45)

    assert [len(article.comments) for article in articles[::20]] == [
        123, 17, 64,
    ]
    assert batch_db.calls == {"articles": 1, "comments": 6, "users": 1 + 2}


def test_request_count_table(session: RepositorySession, db: Database):
    # 100 articles by 35 authors with 750 tags, a comment per article
    # by 80 authors, 20 of them are authors of articles
    db.articles = [
        make_article(
            i,
            author_id=i % 35 + 1,
            tag_ids=range(i * 15 // 2, min(i * 15 // 2 + 10, 750)),
        )
        for i in range(100)
    ]
    db.users = [make_user(i) for i in range(1, 96)]
    db.tags = [make_tag(i) for i in range(750)]
    db.comments = [make_comment(i, i, i % 80 + 16) for i in range(100)]

    session.articles(limit=100)

    assert db.calls == {
        "articles": 1,
        "users": 1 + 1,
        "tags": 2,
        "comments": 5,
    }


def test_failed_page_is_not_cached(session: RepositorySession, db: Database):
    db.comments = [make_comment(i, 1, 1) for i in range(60)]
    db.failing_offsets = {50}

    with pytest.raises(DatabaseError):
        session.articles()

    assert len(session.articles()[0].comments) == 60
    assert db.calls["articles"] == 2


@pytest.mark.asyncio
async def test_async_call(
    async_session: AsyncRepositorySession,
    db: Database,
    expected_articles: list[Article],
):
    assert await async_session.articles() == expected_articles
    assert await async_session.async_articles() == expected_articles
    assert db.calls == {"articles": 2, "users": 2, "tags": 1, "comments": 1}


@pytest.mark.asyncio
async def test_async_selections(async_session: AsyncRepositorySession):
    articles = await async_session.article_pages.all()
    iterated = [item async for item in async_session.article_pages.iterate()]
    pages = [page async for page in async_session.article_pages.pages()]

    assert iterated == articles
    assert [len(page.results) for page in pages] == [2, 1]
    assert await async_session.users.one(ids=[1]) is articles[0].author


@pytest.mark.asyncio
async def test_async_get_and_populate(async_session: AsyncRepositorySession):
    user = await async_session.get(User, 2)
    row = {"id": 1, "metadata": {"author_id": 2, "language": "ru"}}

    post = await async_session.populate(retort.load(row, Post))

    assert post.metadata.author is user


def test_one_does_not_load_many(session: RepositorySession, db: Database):
    with pytest.raises(OneResultError):
        session.article_pages.one()

    assert db.calls == {"articles/page": 2}


class TenantRepository(Repository):
    """Repository with a positional-only argument having a default."""

    def get_tenant_users(
        self,
        ids: Sequence[int],
        tenant: str = "public",
        /,
    ) -> list[User]:
        return [User(user_id, tenant) for user_id in ids]


class TenantSession(Session):
    users = source(
        TenantRepository.get_tenant_users,
        model=User,
        by={"id": "ids"},
    )


def test_get_uses_defaults(mappers: Registry, db: Database):
    session = TenantSession(mappers, {TenantRepository: TenantRepository(db)})

    assert session.get(User, 1) == User(1, "public")


def test_populate_models_of_different_classes(session: RepositorySession):
    review = retort.load({"id": 1, "author_id": 1}, Review)

    with pytest.raises(UnexpectedDataError):
        session.populate([User(1, "user1"), review])


def test_populate_without_source(mappers: Registry, db: Database):
    session = TenantSession(mappers, {TenantRepository: TenantRepository(db)})
    article = retort.load(make_article(1), Article)

    with pytest.raises(MissingSourceError) as error:
        session.populate(article)

    assert error.value.target is Tag


class SpecialArticle(Article):
    """Subclass of a model returned by one of the methods."""


class MixedRepository(Repository):
    """Repository returning a new article and a special known one."""

    def __init__(self, db: Database) -> None:
        super().__init__(db)
        self.new = retort.load(make_article(2, author_id=2), Article)

    def get_mixed_articles(self) -> list[Article]:
        author = User(1, "user1")
        special = SpecialArticle(1, "article1", 1, [], author, [], [])
        return [self.new, special]


class MixedSession(RepositorySession):
    mixed = source(MixedRepository.get_mixed_articles, model=Article)


def test_replacement_keeps_type(mappers: Registry, db: Database):
    repository = MixedRepository(db)
    session = MixedSession(mappers, {MixedRepository: repository})
    session.articles(limit=1)

    with pytest.raises(UnexpectedDataError):
        session.mixed()

    assert isinstance(repository.new.author, Omitted)


def test_source_types(session: RepositorySession):
    articles: list[Article] = session.articles(limit=1)
    article: Article = session.articles.one(limit=1)
    users: list[User] = session.users.all(ids=[1])
    user: User | None = session.get(User, 1)

    assert (articles[0], user) == (article, users[0])
