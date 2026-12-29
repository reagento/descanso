"""Client of the in-memory database usable by sessions."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

from descanso.orm import Batch, many
from .database import Database
from .models import Article, User, model_loader

T = TypeVar("T")


@dataclass(frozen=True)
class Decoded:
    """Prepared response with decoded data of any shape."""

    data: object
    result_type: object = object

    def complete(self) -> object:
        return model_loader.load(self.data, self.result_type)

    def can_complete_record(self, model: type) -> bool:
        return True

    def complete_record(self, data: Mapping[str, object], model: type[T]) -> T:
        record: T = model_loader.load(data, model)
        return record


@dataclass(frozen=True)
class Echo:
    """Prepared method returning the data as the result of a type."""

    data: object
    result_type: object

    def prepare(self) -> Decoded:
        return Decoded(self.data, self.result_type)

    async def prepare_async(self) -> Decoded:
        return self.prepare()


def creator(model: type[T]) -> Callable[[Mapping[str, object]], T]:
    """Return a function creating models with the test model loader."""
    return lambda row: model_loader.load(row, model)


def users_batch(rows: Sequence[Mapping[str, object]]) -> Batch[User]:
    return Batch(User, rows, creator(User))


class Store:
    """Client reading the database, calls are counted by the database."""

    def __init__(self, db: Database) -> None:
        self.db = db

    @many
    def get_articles(self, offset: int = 0, limit: int = 2) -> Batch[Article]:
        rows = self.db.get_articles(offset, limit)
        return Batch(Article, rows, creator(Article))

    @many
    def get_users(self, ids: Sequence[int]) -> Batch[User]:
        return users_batch(self.db.get_users(ids))

    @many
    def get_users_by_email(self, emails: Sequence[str]) -> Batch[User]:
        return users_batch(self.db.get_users_by_email(emails))

    @many
    def get_tags(self, ids: Sequence[int]) -> Decoded:
        return Decoded(self.db.get_tags(ids))

    @many
    def get_comments(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 50,
    ) -> Decoded:
        return Decoded(self.db.get_comments(parent_ids, offset, limit))

    @many
    def get_article_page(self, offset: int = 0, limit: int = 2) -> Decoded:
        return Decoded(self.db.get_article_page(offset, limit))

    @many
    def get_groups(self, offset: int = 0, limit: int = 2) -> Decoded:
        return Decoded(self.db.get_groups(offset, limit))
