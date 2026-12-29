"""Splitting keys into batches and reading pages of every batch."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

import pytest

from descanso.orm import (
    Batch,
    IdentityMap,
    NonPositiveLimitError,
    OffsetPagination,
    RepeatedPageError,
    ResponseFormat,
    ResponsePage,
    UnsupportedMethodError,
    field,
    loader,
    many,
)
from descanso.orm.core.resolver import AsyncResolver, Resolver
from ...database import Database, DatabaseError
from ...mapping import Sources, make_registry
from ...models import Article, Invite, User
from ...rows import make_article, make_comment, make_tag, make_user
from ...store import Decoded, Store, creator
from ..roots import resolve_all, resolve_all_async, resolve_one

T = TypeVar("T")


class EndlessResult(ResponseFormat):
    """Broken pagination which always requests the same page."""

    def first_params(self) -> Mapping[str, object]:
        return {}

    def extract(
        self,
        response: object,
        params: Mapping[str, object],
    ) -> ResponsePage:
        return ResponsePage([], {})


class UsersTable:
    @many
    def by_ids(self, ids: list[int], /, *, active: bool = True) -> Decoded:
        return Decoded([{"id": i, "active": active} for i in ids])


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


def test_batches_and_pages(resolver: Resolver, batch_db: Database):
    articles = resolve_all(resolver, batch_db.articles, Article)

    assert [len(article.comments) for article in articles[::20]] == [
        123, 17, 64,
    ]
    assert batch_db.calls == {"comments": 6, "users": 1 + 2}


@pytest.mark.asyncio
async def test_batches_and_pages_async(
    async_resolver: AsyncResolver,
    batch_db: Database,
):
    articles = await resolve_all_async(
        async_resolver,
        batch_db.articles,
        Article,
    )

    assert [len(article.comments) for article in articles[::20]] == [
        123, 17, 64,
    ]
    assert batch_db.calls == {"comments": 6, "users": 1 + 2}


def test_request_count_table(resolver: Resolver, db: Database):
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

    resolve_all(resolver, db.articles, Article)

    assert db.calls == {"users": 1 + 1, "tags": 2, "comments": 5}


def test_keys_are_deduplicated_and_batched():
    users = loader(Store.get_users, "ids", batch_size=2)

    calls = [reader.next_call() for reader in users.readers_for_keys(
        [3, 1, 3, 2],
    )]

    assert calls == [([], {"ids": [3, 1]}), ([], {"ids": [2]})]


def test_positional_only_key():
    users = loader(UsersTable.by_ids, "ids")

    [reader] = users.readers_for_keys([1])

    assert reader.next_call() == ([[1]], {"active": True})


class TenantTable:
    @many
    def by_ids(
        self,
        tenant: str = "public",
        ids: Sequence[int] = (),
        /,
    ) -> Decoded:
        return Decoded([{"id": i, "tenant": tenant} for i in ids])


def test_positional_only_default_before_key():
    users = loader(TenantTable.by_ids, "ids")

    [reader] = users.readers_for_keys([42])

    assert reader.next_call() == (["public", [42]], {})


@dataclass(frozen=True)
class PageOfUsers:
    """Response of a page creating users by rules of the page."""

    data: object
    page: int
    users: "PagedUsers"
    result_type: object = object

    def complete(self) -> object:
        return self.data

    def can_complete_record(self, model: type) -> bool:
        return model is User

    def complete_record(self, data: Mapping[str, object], model: type[T]) -> T:
        user = self.users.create(data, self.page)
        assert isinstance(user, model)
        return user



class PagedUsers:
    """Users of one email on pages, every page creates its own models.

    `failing_page` makes model creation of the page fail once.
    """

    def __init__(self, db: Database) -> None:
        self.db = db
        self.failing_page: int | None = None

    @many
    def by_ids(self, ids: list[int]) -> Batch[User]:
        return Batch(User, self.db.get_users(ids), creator(User))

    @many
    def by_emails(
        self,
        emails: list[str],
        offset: int = 0,
        limit: int = 1,
    ) -> PageOfUsers:
        users = self.db.get_users_by_email(emails)
        page = {"items": users[offset:offset + limit], "total": len(users)}
        return PageOfUsers(page, offset, self)

    def create(self, row: Mapping[str, object], page: int) -> User:
        if page == self.failing_page:
            self.failing_page = None
            raise DatabaseError
        return User(int(str(row["id"])), f"page{page}")


def paged_resolver(db: Database) -> tuple[Resolver, PagedUsers]:
    users = PagedUsers(db)
    mappers = make_registry(Sources(
        users=loader(PagedUsers.by_ids, "ids"),
        users_by_email=loader(
            PagedUsers.by_emails,
            "emails",
            result=OffsetPagination(
                limit=1,
                items=field.items,
                total=field.total,
            ),
        ),
        tags=loader(Store.get_tags, "ids"),
        comments=loader(Store.get_comments, "parent_ids"),
    ))
    return Resolver(mappers, {PagedUsers: users}, IdentityMap()), users


def test_pages_create_their_models(db: Database):
    db.users = [{**make_user(i), "email": "same@test"} for i in (1, 2)]
    db.users.append(make_user(3))
    resolver, _ = paged_resolver(db)
    invite = {"id": 1, "inviter_id": 3, "email": "same@test"}

    result = resolve_one(resolver, invite, Invite)

    assert result.invitees == [User(1, "page0"), User(2, "page1")]


def test_failed_model_creation_is_not_cached(db: Database):
    db.users = [{**make_user(i), "email": "same@test"} for i in (1, 2, 3)]
    resolver, users = paged_resolver(db)
    cached = resolver.get(User, 3)
    users.failing_page = 1
    invite = {"id": 1, "inviter_id": 3, "email": "same@test"}
    with pytest.raises(DatabaseError):
        resolve_one(resolver, invite, Invite)
    assert resolver.identity_map.find(User, 1) is None

    result = resolve_one(resolver, invite, Invite)

    assert result.invitees[1] == User(2, "page1")
    assert result.inviter is cached
    assert result.invitees[2] is cached

def test_plain_function():
    with pytest.raises(UnsupportedMethodError):
        loader(Database.get_users, "ids")  # type: ignore[arg-type]


def test_non_positive_batch_size():
    with pytest.raises(NonPositiveLimitError):
        loader(Store.get_users, "ids", batch_size=0)


def test_failed_page_is_not_cached(resolver: Resolver, db: Database):
    db.comments = [make_comment(i, 1, 1) for i in range(60)]
    db.failing_offsets = {50}

    with pytest.raises(DatabaseError):
        resolve_all(resolver, db.articles, Article)
    result = resolve_all(resolver, db.articles, Article)

    assert len(result[0].comments) == 60


@pytest.mark.asyncio
async def test_failed_page_is_not_cached_async(
    async_resolver: AsyncResolver,
    db: Database,
):
    db.comments = [make_comment(i, 1, 1) for i in range(60)]
    db.failing_offsets = {50}

    with pytest.raises(DatabaseError):
        await resolve_all_async(async_resolver, db.articles, Article)
    result = await resolve_all_async(async_resolver, db.articles, Article)

    assert len(result[0].comments) == 60


def test_page_shorter_than_limit(resolver: Resolver, db: Database):
    db.comments = [make_comment(i, 1, 1) for i in range(60)]
    db.max_page_size = 30

    result = resolve_all(resolver, db.articles, Article)

    assert len(result[0].comments) == 60
    assert db.calls["comments"] == 2


def test_repeated_page():
    users = loader(Store.get_users, "ids", result=EndlessResult())
    [reader] = users.readers_for_keys([1])
    reader.next_call()
    reader.accept(Decoded([]))

    with pytest.raises(RepeatedPageError):
        reader.next_call()
