"""Prepared response of clients other than Descanso."""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from types import GenericAlias
from typing import Generic, TypeVar

from descanso.orm.core.errors import UnexpectedDataError

_T = TypeVar("_T")
_ResultT = TypeVar("_ResultT")

Row = Mapping[str, object]


@dataclass(frozen=True, slots=True)
class Batch(Generic[_T]):
    """Records of models read by a client and a way to create models.

    `rows` must stay available after the client releases its resources.
    `finish` creates a model from a row with ready related models, keeping
    them as is.
    """

    model: type[_T]
    rows: Sequence[Row]
    finish: Callable[[Row], _T]

    @property
    def data(self) -> list[Row]:
        return list(self.rows)

    @property
    def result_type(self) -> object:
        return GenericAlias(list, (self.model,))

    def complete(self) -> list[_T]:
        return [self.finish(row) for row in self.rows]

    def can_complete_record(self, model: type) -> bool:
        return issubclass(self.model, model)

    def complete_record(self, data: Row, model: type[_ResultT]) -> _ResultT:
        instance = self.finish(data)
        if not isinstance(instance, model):
            raise UnexpectedDataError(model, instance)
        return instance
