"""Checks of sources made before the first request."""

from collections.abc import Sequence

import pytest

from descanso.orm import (
    AsyncMethodError,
    ClientNotFoundError,
    DuplicateSourceError,
    EachInPathError,
    MissingSourceError,
    MissingStepError,
    Registry,
    Session,
    StepCycleError,
    UnknownArgumentError,
    UnmappedTypeError,
    field,
    select,
    single,
    source,
)
from ..database import Database
from ..mapping import retort
from ..models import Article, Comment, Tag, User
from ..repository import AsyncRepository, Repository
from ..rows import make_user
from ..search import CommentSearch, SearchSources
from ..sources import (
    AsyncRepositorySession,
    RepositorySession,
    RepositorySources,
)


class ReplicaRepository(Repository):
    """Repository of another database with the same methods."""


class RenamedUsers(Repository):
    """Repository overriding a method of the base class."""

    def get_users(self, ids: Sequence[int]) -> list[User]:
        return [User(user_id, "renamed") for user_id in ids]


def test_inherited_method(mappers: Registry, db: Database):
    replica = ReplicaRepository(db)
    session = RepositorySession(mappers, {ReplicaRepository: replica})

    assert session.get(User, 1) == User(1, "user1")


def test_ambiguous_client(mappers: Registry, db: Database):
    clients = {
        Repository: Repository(db),
        ReplicaRepository: ReplicaRepository(db),
    }

    with pytest.raises(ClientNotFoundError) as error:
        RepositorySession(mappers, clients)

    assert error.value.candidates == [Repository, ReplicaRepository]


def test_overridden_method(mappers: Registry, db: Database):
    with pytest.raises(ClientNotFoundError) as error:
        RepositorySession(mappers, {RenamedUsers: RenamedUsers(db)})

    assert error.value.candidates == []


def test_unregistered_client(mappers: Registry):
    with pytest.raises(ClientNotFoundError):
        RepositorySession(mappers, {})


def test_unknown_argument():
    with pytest.raises(UnknownArgumentError) as error:
        source(Repository.get_users, model=User, by={"id": "user_ids"})

    assert error.value.argument == "user_ids"


def test_duplicate_source(mappers: Registry, repository: Repository):
    class TwoUserSources(RepositorySources, Session):
        more_users = source(
            Repository.get_users,
            model=User,
            by={"id": "ids"},
        )

    with pytest.raises(DuplicateSourceError) as error:
        TwoUserSources(mappers, {Repository: repository})

    assert (error.value.model, error.value.field) == (User, "id")


def test_missing_source(mappers: Registry, repository: Repository):
    class NoTags(Session):
        articles = source(Repository.get_articles, model=Article)
        users = source(Repository.get_users, model=User, by={"id": "ids"})
        comments = source(
            Repository.get_comments,
            model=Comment,
            path=field.data.comments,
            by={"parent_id": "parent_ids"},
        )

    with pytest.raises(MissingSourceError) as error:
        NoTags(mappers, {Repository: repository})

    assert (error.value.owner, error.value.field) == (Article, "tags")
    assert (error.value.target, error.value.key) == (Tag, "id")


def test_sources_of_unrelated_models(
    mappers: Registry,
    repository: Repository,
):
    class OnlyUsers(Session):
        users = source(Repository.get_users, model=User, by={"id": "ids"})

    session = OnlyUsers(mappers, {Repository: repository})

    assert session.users(ids=[1]) == [User(1, "user1")]


def test_unmapped_model(mappers: Registry, repository: Repository):
    class Unmapped(Session):
        users = source(Repository.get_users, model=Database, by={"id": "ids"})

    with pytest.raises(UnmappedTypeError):
        Unmapped(mappers, {Repository: repository})


def test_overridden_source(mappers: Registry, db: Database):
    class Overriding(RepositorySession):
        users = source(RenamedUsers.get_users, model=User, by={"id": "ids"})

    # methods of the base class are inherited by the registered client
    session = Overriding(mappers, {RenamedUsers: RenamedUsers(db)})

    assert session.get(User, 1) == User(1, "renamed")


def test_async_method_of_sync_session(mappers: Registry, db: Database):
    class AsyncArticles(RepositorySession):
        async_articles = source(
            AsyncRepository.get_articles_async,
            model=Article,
        )

    session = AsyncArticles(mappers, {AsyncRepository: AsyncRepository(db)})

    with pytest.raises(AsyncMethodError):
        session.async_articles()

    assert db.calls == {}


def test_direct_call_does_not_need_session(db: Database):
    assert Repository(db).get_users([1]) == [retort.load(make_user(1), User)]


class WithoutAsyncArticles(AsyncRepositorySession):
    async_articles = None  # type: ignore[assignment]


def test_hidden_source(mappers: Registry, repository: Repository):
    session = WithoutAsyncArticles(mappers, {Repository: repository})

    assert session.async_articles is None


class MissingStepSession(SearchSources, Session):
    search = select(
        CommentSearch.references,
        model=Comment,
        keys=field,
        by={"parent_id": single("parent_id")},
        resolve_by="external_id",
    )


def test_missing_step(mappers: Registry, db: Database):
    clients = {Repository: Repository(db), CommentSearch: CommentSearch(db)}

    with pytest.raises(MissingStepError) as error:
        MissingStepSession(mappers, clients)

    assert error.value.model is Comment
    assert list(error.value.keys) == ["external_id"]


class CycleSession(SearchSources, Session):
    search = select(
        CommentSearch.references,
        model=Comment,
        keys=field,
        by={"parent_id": single("parent_id")},
        resolve_by="external_id",
    )
    by_external = select(
        CommentSearch.resolve,
        model=Comment,
        keys=field.each().id,
        by={"external_id": "external_ids"},
        resolve_by="uuid",
    )
    by_uuid = select(
        CommentSearch.resolve,
        model=Comment,
        keys=field.each().id,
        by={"uuid": "external_ids"},
        resolve_by="external_id",
    )


def test_cycle_of_selects(mappers: Registry, db: Database):
    clients = {Repository: Repository(db), CommentSearch: CommentSearch(db)}

    with pytest.raises(StepCycleError) as error:
        CycleSession(mappers, clients)

    assert list(error.value.keys) == ["external_id", "uuid", "external_id"]


class SharedEndSession(SearchSources, Session):
    search = select(
        CommentSearch.search_one,
        model=Comment,
        keys=field,
        by={"parent_id": single("parent_id")},
    )
    other_search = select(CommentSearch.find, model=Comment, keys=field)


def test_chains_with_shared_end(mappers: Registry, db: Database):
    search = CommentSearch(db)
    clients = {Repository: Repository(db), CommentSearch: search}
    search.hits = [11]

    session = SharedEndSession(mappers, clients)

    assert session.other_search.one().id == 11


def test_each_in_path():
    with pytest.raises(EachInPathError):
        source(Repository.get_tags, model=Tag, path=field.data.each().tags)
