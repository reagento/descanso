"""Passing keys to methods and building their arguments."""

from collections.abc import Sequence

import pytest

from descanso.orm import (
    OffsetPagination,
    Registry,
    Session,
    UnknownArgumentError,
    batch,
    field,
    single,
    source,
)
from ..database import Database
from ..mapping import retort
from ..models import Article, Comment, CommentsPage, Tag, User
from ..repository import Repository
from ..rows import make_comment


class KeyedRepository(Repository):
    """Repository with methods taking keys in other ways, calls are logged."""

    def __init__(self, db: Database) -> None:
        super().__init__(db)
        self.calls: list[tuple[str, object]] = []

    def get_user(self, user_id: int) -> User:
        self.calls.append(("user", user_id))
        return self.get_users([user_id])[0]

    def get_user_list(self, ids: Sequence[int]) -> list[User]:
        self.calls.append(("users", list(ids)))
        return self.get_users(ids)

    def get_article_comments(
        self,
        parent_id: int,
        offset: int = 0,
        limit: int = 50,
    ) -> CommentsPage:
        self.calls.append(("comments", (parent_id, offset)))
        page = self.db.get_comments([parent_id], offset, limit)
        return retort.load(page, CommentsPage)

    def search_users(self, body: dict[str, object]) -> dict[str, object]:
        self.calls.append(("search", body))
        ids = body["ids"]
        offset = body["offset"]
        limit = body["limit"]
        assert isinstance(ids, list)
        assert isinstance(offset, int)
        assert isinstance(limit, int)
        users = self.get_users(ids)
        return {"results": users[offset:offset + limit], "count": len(users)}


class RelatedSources:
    """Sources of articles and tags."""

    articles = source(Repository.get_articles, model=Article)
    tags = source(
        Repository.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
    )


class SingleKeySession(RelatedSources, Session):
    users = source(
        KeyedRepository.get_user,
        model=User,
        by={"id": single("user_id")},
    )
    comments = source(
        KeyedRepository.get_article_comments,
        model=Comment,
        path=field.data.comments,
        by={"parent_id": single("parent_id")},
        pagination=OffsetPagination(limit=1, total=field.meta.total),
    )


class SmallBatchSession(RelatedSources, Session):
    users = source(
        KeyedRepository.get_user_list,
        model=User,
        by={"id": batch("ids", size=1)},
    )
    comments = source(
        KeyedRepository.get_article_comments,
        model=Comment,
        path=field.data.comments,
        by={"parent_id": single("parent_id")},
    )


class DirectorySession(RelatedSources, Session):
    users = source(
        KeyedRepository.search_users,
        model=User,
        path=field.results,
        by={"id": "ids"},
        pagination=OffsetPagination(limit=1, total=field.count),
        build_kwargs=lambda ids, **page: {"body": {"ids": ids, **page}},
    )
    comments = source(
        KeyedRepository.get_article_comments,
        model=Comment,
        path=field.data.comments,
        by={"parent_id": single("parent_id")},
    )


@pytest.fixture
def repository(db: Database) -> KeyedRepository:
    return KeyedRepository(db)


@pytest.fixture
def single_keys(
    mappers: Registry,
    repository: KeyedRepository,
) -> SingleKeySession:
    return SingleKeySession(mappers, {KeyedRepository: repository})


def calls_of(repository: KeyedRepository, name: str) -> list[object]:
    return [item for method, item in repository.calls if method == name]


def test_single_key(
    single_keys: SingleKeySession,
    repository: KeyedRepository,
):
    assert single_keys.get(User, 2) == User(2, "user2")
    assert repository.calls == [("user", 2)]


def test_single_keys_of_relationships(
    single_keys: SingleKeySession,
    repository: KeyedRepository,
):
    articles = single_keys.articles()

    assert [comment.id for comment in articles[0].comments] == [10, 11]
    assert articles[1].comments == []
    assert calls_of(repository, "user") == [1, 2, 3]


def test_pages_of_every_key(
    single_keys: SingleKeySession,
    repository: KeyedRepository,
):
    single_keys.articles()

    assert calls_of(repository, "comments") == [(1, 0), (1, 1), (2, 0)]


def test_batches_of_one_key(mappers: Registry, repository: KeyedRepository):
    session = SmallBatchSession(mappers, {KeyedRepository: repository})

    session.articles()

    assert calls_of(repository, "users") == [[1], [2], [3]]


@pytest.fixture
def directory(
    mappers: Registry,
    repository: KeyedRepository,
) -> DirectorySession:
    return DirectorySession(mappers, {KeyedRepository: repository})


def test_build_kwargs(
    directory: DirectorySession,
    repository: KeyedRepository,
):
    page = directory.users(ids=[1, 2])

    assert page == {"results": [User(1, "user1")], "count": 2}
    assert repository.calls == [
        ("search", {"ids": [1, 2], "offset": 0, "limit": 1}),
    ]


def test_build_kwargs_with_passed_page(
    directory: DirectorySession,
    repository: KeyedRepository,
):
    directory.users(ids=[1, 2], offset=1)

    assert calls_of(repository, "search") == [
        {"ids": [1, 2], "offset": 1, "limit": 1},
    ]


def test_build_kwargs_of_all_pages(
    directory: DirectorySession,
    repository: KeyedRepository,
):
    users = directory.users.all(ids=[1, 2])

    assert users == [User(1, "user1"), User(2, "user2")]
    assert calls_of(repository, "search") == [
        {"ids": [1, 2], "offset": 0, "limit": 1},
        {"ids": [1, 2], "offset": 1, "limit": 1},
    ]


def test_build_kwargs_of_relationships(
    directory: DirectorySession,
    repository: KeyedRepository,
    db: Database,
):
    db.comments.append(make_comment(12, parent_id=2, author_id=2))

    articles = directory.articles()

    assert articles[1].comments[0].author is articles[1].author
    assert len(calls_of(repository, "search")) == 3


def test_keys_are_checked_by_build_kwargs():
    with pytest.raises(UnknownArgumentError) as error:
        source(
            KeyedRepository.search_users,
            model=User,
            by={"id": "body"},
            build_kwargs=lambda ids: {"body": ids},
        )

    assert error.value.argument == "body"


def test_build_kwargs_types(directory: DirectorySession):
    page: dict[str, object] = directory.users(ids=[1], offset=0)
    users: list[User] = directory.users.all(ids=[1])

    assert page["results"] == users
