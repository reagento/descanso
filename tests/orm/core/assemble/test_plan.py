"""Assembling of models with relationships of all kinds."""

from typing import TypeVar

import pytest

from descanso.orm import Batch, IdentityMap, loader, many
from descanso.orm.core._records import FetchedRecord, fetched_records
from descanso.orm.core.assemble._plan import LoadingPlan
from descanso.orm.core.errors import (
    LoadingOrderError,
    LoadingOrderProblem,
    MissingFieldError,
    MissingRelatedError,
)
from descanso.orm.core.resolver import AsyncResolver, Resolver
from ...database import Database
from ...mapping import Sources, make_registry
from ...models import (
    Article,
    Comment,
    Digest,
    Invite,
    Post,
    PostMetadata,
    Review,
    Tag,
    User,
)
from ...store import Decoded, Store
from ..roots import resolve_all, resolve_all_async, resolve_one

T = TypeVar("T")


def test_relationships(
    resolver: Resolver,
    db: Database,
    expected_articles: list[Article],
):
    result = resolve_all(resolver, db.articles[:2], Article)

    assert result == expected_articles
    assert db.calls == {"users": 2, "tags": 1, "comments": 1}


@pytest.mark.asyncio
async def test_relationships_async(
    async_resolver: AsyncResolver,
    db: Database,
    expected_articles: list[Article],
):
    result = await resolve_all_async(async_resolver, db.articles[:2], Article)

    assert result == expected_articles
    assert db.calls == {"users": 2, "tags": 1, "comments": 1}


def test_related_models_are_shared(resolver: Resolver, db: Database):
    article = resolve_one(resolver, db.articles[0], Article)

    assert article.author is article.comments[1].author
    assert article.tags[0] is article.tags[2]


def test_array_of_short_objects(resolver: Resolver, db: Database):
    digest = {"id": 1, "featured": [{"id": 3}, {"id": 1}]}

    result = resolve_one(resolver, digest, Digest)

    assert result == Digest(1, [Tag(3, "tag3"), Tag(1, "tag1")])


def test_nested_property_path(resolver: Resolver):
    posts = [{"id": 1, "metadata": {"author_id": 2, "language": "ru"}}]

    result = resolve_all(resolver, posts, Post)

    assert result == [Post(1, PostMetadata("ru", User(2, "user2")))]


def test_relationships_from_same_source(resolver: Resolver):
    review = resolve_one(resolver, {"id": 1, "author": {"id": 2}}, Review)

    assert review == Review(1, User(2, "user2"), User(2, "user2"))
    assert review.author is review.first_author


def test_missing_related(resolver: Resolver, db: Database):
    db.users = []

    with pytest.raises(MissingRelatedError) as error:
        resolve_all(resolver, db.articles, Article)

    assert (error.value.model, error.value.key) == (User, "id")


def make_plan(
    resolver: Resolver,
    model: type[T],
    rows: list[dict[str, object]],
) -> LoadingPlan[T]:
    return LoadingPlan(
        resolver.registry,
        resolver.identity_map,
        model,
        fetched_records(rows, Decoded(rows)),
    )


def test_next_level_waits_for_accept(resolver: Resolver, db: Database):
    plan = make_plan(resolver, Article, list(db.articles))
    first_level = [plan.next_request() for _ in range(3)]

    with pytest.raises(LoadingOrderError) as error:
        plan.next_request()

    assert error.value.problem is LoadingOrderProblem.LEVEL_NOT_ACCEPTED
    assert None not in first_level


def test_result_waits_for_loading(resolver: Resolver, db: Database):
    plan = make_plan(resolver, Article, list(db.articles))

    with pytest.raises(LoadingOrderError) as error:
        plan.result()

    assert error.value.problem is LoadingOrderProblem.NOT_COMPLETE


def test_failed_accept_is_not_complete(resolver: Resolver):
    resolver.get(User, 1)  # only invitees remain to load
    invite = {"id": 1, "inviter_id": 1, "email": "user1@test"}
    plan = make_plan(resolver, Invite, [invite])
    invitees = plan.next_request()
    assert invitees is not None
    without_key = {"email": "user1@test"}
    with pytest.raises(MissingFieldError):
        plan.accept(invitees, [FetchedRecord(without_key, Decoded([]))])

    with pytest.raises(LoadingOrderError) as error:
        plan.result()

    assert error.value.problem is LoadingOrderProblem.NOT_COMPLETE


def test_duplicate_accept_is_rejected(resolver: Resolver, db: Database):
    resolver.get(User, 1)  # only invitees remain to load
    invite = {"id": 1, "inviter_id": 1, "email": "user1@test"}
    plan = make_plan(resolver, Invite, [invite])
    invitees = plan.next_request()
    assert invitees is not None
    rows = db.get_users_by_email(["user1@test"])
    plan.accept(invitees, fetched_records(rows, Decoded(rows)))
    with pytest.raises(LoadingOrderError) as error:
        plan.accept(invitees, [])

    assert error.value.problem is LoadingOrderProblem.NOT_PENDING

    assert plan.result()[0].invitees == [User(1, "user1")]


def test_unloaded_collection_is_not_empty(resolver: Resolver, db: Database):
    plan = make_plan(resolver, Article, list(db.articles))
    comments = resolver.registry.mapper_for(Comment)
    assert comments is not None

    with pytest.raises(LoadingOrderError) as error:
        plan.collection(comments, "parent_id", 1)

    assert error.value.problem is LoadingOrderProblem.COLLECTION_NOT_LOADED


def test_root_without_primary_key(resolver: Resolver):
    with pytest.raises(MissingFieldError) as error:
        resolve_one(resolver, {"title": "untitled"}, Article)

    assert (error.value.model, error.value.field) == (Article, "id")


def test_related_record_without_primary_key(
    resolver: Resolver,
    db: Database,
):
    del db.users[0]["id"]
    invite = {"id": 1, "inviter_id": 2, "email": "user1@test"}

    with pytest.raises(MissingFieldError) as error:
        resolve_one(resolver, invite, Invite)

    assert (error.value.model, error.value.field) == (User, "id")


class NamedUsers:
    """Two sources of users creating models by different rules."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @many
    def by_ids(self, ids: list[int]) -> Batch[User]:
        return self._users(self.db.get_users(ids), "by id")

    @many
    def by_emails(self, emails: list[str]) -> Batch[User]:
        return self._users(self.db.get_users_by_email(emails), "by email")

    def _users(self, rows: list[dict[str, object]], name: str) -> Batch[User]:
        return Batch(User, rows, lambda row: User(int(str(row["id"])), name))


def test_models_are_created_by_their_sources(db: Database):
    mappers = make_registry(Sources(
        users=loader(NamedUsers.by_ids, "ids"),
        users_by_email=loader(NamedUsers.by_emails, "emails"),
        tags=loader(Store.get_tags, "ids"),
        comments=loader(Store.get_comments, "parent_ids"),
    ))
    resolver = Resolver(mappers, {NamedUsers: NamedUsers(db)}, IdentityMap())
    invite = {"id": 1, "inviter_id": 2, "email": "user1@test"}

    result = resolve_one(resolver, invite, Invite)

    assert result == Invite(1, User(2, "by id"), [User(1, "by email")])
