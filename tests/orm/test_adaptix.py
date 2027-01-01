"""Adaptix recipe creating models before their relationships are loaded."""

from dataclasses import dataclass, field
from datetime import datetime

from adaptix import Omitted, Retort

from descanso.orm import Registry, Relationship, local, remote
from descanso.orm.adaptix import orm_recipe


@dataclass
class User:
    id: int


@dataclass
class Detail:
    name: str = ""


@dataclass
class Article:
    id: int
    author: User
    created: datetime
    author_id: int
    tag_ids: list[int]
    editor: User | None = None
    tags: list[User] = field(default_factory=list)
    details: "list[Detail]" = field(default_factory=list)
    reviewer: User = field(init=False)


class Note:
    """Model converting a constructor argument to the stored type."""

    created: datetime

    def __init__(self, created: str, author: User) -> None:
        self.created = datetime.fromisoformat(created)
        self.author = author


class Event:
    """Model created by `__new__` with the default `__init__`."""

    created: object
    author: object

    def __new__(cls, created: datetime, author: User) -> "Event":  # noqa: PYI034
        event = super().__new__(cls)
        event.created = created
        event.author = author
        return event


def make_retort() -> Retort:
    mappers = Registry()
    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
            "editor": Relationship(User, local.author_id == remote.id),
            "tags": Relationship(User, remote.id.in_(local.tag_ids)),
            "reviewer": Relationship(User, local.author_id == remote.id),
        },
    )
    mappers.map_imperatively(
        Note,
        properties={"author": Relationship(User, local.id == remote.id)},
    )
    mappers.map_imperatively(
        Event,
        properties={"author": Relationship(User, local.id == remote.id)},
    )
    mappers.map_imperatively(User)
    mappers.configure()
    return Retort(recipe=orm_recipe(mappers))


def article_row() -> dict[str, object]:
    return {
        "id": 1,
        "created": "2020-01-02T03:04:05",
        "author_id": 2,
        "tag_ids": [],
    }


def test_load():
    article = make_retort().load(article_row(), Article)

    assert article.created == datetime(2020, 1, 2, 3, 4, 5)  # noqa: DTZ001
    assert (article.author_id, article.tag_ids) == (2, [])
    assert isinstance(article.author, Omitted)
    assert article.editor is None
    assert article.tags == []
    assert not hasattr(article, "reviewer")


def test_relationships_in_data_are_skipped():
    row = {**article_row(), "author": {"id": 3}, "tags": [{"id": 4}]}

    article = make_retort().load(row, Article)

    assert isinstance(article.author, Omitted)
    assert article.tags == []


def test_relationships_are_not_dumped():
    retort = make_retort()
    article = retort.load(article_row(), Article)
    article.author = User(2)

    dumped = retort.dump(article)

    assert "author" not in dumped
    assert dumped["author_id"] == 2


def test_models_without_relationships():
    assert make_retort().load({"id": 1}, User) == User(1)


def test_constructor_annotations():
    note = make_retort().load({"created": "2020-01-02T03:04:05"}, Note)

    assert note.created == datetime(2020, 1, 2, 3, 4, 5)  # noqa: DTZ001
    assert isinstance(note.author, Omitted)


def test_forward_references():
    row = {**article_row(), "details": [{"name": "a"}]}

    assert make_retort().load(row, Article).details == [Detail("a")]


def test_new_annotations():
    event = make_retort().load({"created": "2020-01-02T03:04:05"}, Event)

    assert event.created == datetime(2020, 1, 2, 3, 4, 5)  # noqa: DTZ001
