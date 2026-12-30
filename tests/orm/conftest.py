"""Default test data."""

import pytest

from descanso.orm import Registry
from .database import Database
from .mapping import make_registry
from .models import Article, Comment, Tag, User
from .repository import AsyncRepository, Repository
from .rows import make_article, make_comment, make_tag, make_user
from .sources import AsyncRepositorySession, RepositorySession


@pytest.fixture
def db() -> Database:
    return Database(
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


@pytest.fixture
def expected_articles() -> list[Article]:
    """Models of the first two articles of `db`."""
    return [
        Article(
            id=1,
            title="article1",
            author_id=1,
            tag_ids=[3, 1, 3],
            author=User(1, "user1"),
            tags=[Tag(3, "tag3"), Tag(1, "tag1"), Tag(3, "tag3")],
            comments=[
                Comment(10, 1, "comment10", 3, User(3, "user3")),
                Comment(11, 1, "comment11", 1, User(1, "user1")),
            ],
        ),
        Article(
            id=2,
            title="article2",
            author_id=2,
            tag_ids=[],
            author=User(2, "user2"),
            tags=[],
            comments=[],
        ),
    ]


@pytest.fixture
def mappers() -> Registry:
    return make_registry()


@pytest.fixture
def repository(db: Database) -> Repository:
    return Repository(db)


@pytest.fixture
def session(mappers: Registry, repository: Repository) -> RepositorySession:
    return RepositorySession(mappers, {Repository: repository})


@pytest.fixture
def async_session(
    mappers: Registry,
    db: Database,
) -> AsyncRepositorySession:
    clients = {AsyncRepository: AsyncRepository(db)}
    return AsyncRepositorySession(mappers, clients)
