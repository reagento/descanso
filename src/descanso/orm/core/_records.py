from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

from descanso.orm.core.errors import UnexpectedDataError
from descanso.orm.core.fetch.prepared import PreparedResponse

_T = TypeVar("_T")


@dataclass(frozen=True, slots=True)
class FetchedRecord:
    """Decoded data of a model and the response it was read from."""

    data: Mapping[str, object]
    response: PreparedResponse[object]

    def finish(self, prepared: Mapping[str, object], model: type[_T]) -> _T:
        """Create the model from data with ready related models."""
        return self.response.complete_record(prepared, model)


def as_record(record: object) -> Mapping[str, object]:
    if not isinstance(record, Mapping):
        raise UnexpectedDataError(Mapping, record)
    return record


def fetched_records(
    items: Sequence[object],
    response: PreparedResponse[object],
) -> list[FetchedRecord]:
    return [FetchedRecord(as_record(item), response) for item in items]


def as_list(record: object) -> list[object]:
    if not isinstance(record, list):
        raise UnexpectedDataError(list, record)
    return record


def with_value(
    record: Mapping[str, object],
    path: Sequence[str],
    value: object,
) -> Mapping[str, object]:
    """Return a copy of the record with the value written at the path.

    Data is not changed if an intermediate object is null or missing.
    """
    name, *rest = path
    if not rest:
        return {**record, name: value}
    nested = record.get(name)
    if nested is None:
        return record
    return {**record, name: with_value(as_record(nested), rest, value)}


def value_at(record: object, steps: Sequence[str]) -> object:
    for step in steps:
        record = as_record(record)[step]
    return record
