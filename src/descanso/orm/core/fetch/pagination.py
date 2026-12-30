"""Rules of requesting pages of a selection."""

from collections.abc import Mapping, Sequence
from typing import Protocol

from descanso.orm.core._access import is_missing, read
from descanso.orm.core.declare.paths import FieldPath, plain_steps
from descanso.orm.core.errors import (
    EmptyPageError,
    NonPositiveLimitError,
    ResponsePathError,
    UnexpectedDataError,
    UnexpectedValueError,
)


class Pagination(Protocol):
    """Parameters of the first page and of every next one.

    `next_params()` gets the response, arguments of its request before
    `build_kwargs` and the number of items in it: models of a source or
    keys of a select. It returns parameters replacing the ones of the last
    request or None after the last page.
    """

    def first_params(self) -> Mapping[str, object]:
        raise NotImplementedError

    def next_params(
        self,
        response: object,
        params: Mapping[str, object],
        received: int,
    ) -> Mapping[str, object] | None:
        raise NotImplementedError


class OffsetPagination(Pagination):
    """Pages addressed by the offset of the first model and their size.

    `total` is the path to the number of all models of the selection.
    The offset grows by the number of received models, the limit of the
    first page is kept.
    """

    def __init__(
        self,
        limit: int,
        total: FieldPath,
        offset_param: str = "offset",
        limit_param: str = "limit",
    ) -> None:
        if limit <= 0:
            raise NonPositiveLimitError("limit", limit)
        self._limit = limit
        self._total = plain_steps(total, "OffsetPagination.total")
        self._offset_param = offset_param
        self._limit_param = limit_param

    def first_params(self) -> Mapping[str, object]:
        return self._params(0)

    def next_params(
        self,
        response: object,
        params: Mapping[str, object],
        received: int,
    ) -> Mapping[str, object] | None:
        total = read_field(repr(self), response, self._total)
        offset = params[self._offset_param]
        if not isinstance(total, int):
            raise UnexpectedValueError(repr(self), self._total, int, total)
        if not isinstance(offset, int):
            raise UnexpectedDataError(int, offset)
        offset += received
        if offset >= total:
            return None
        if not received:
            raise EmptyPageError(offset, total)
        return {self._offset_param: offset}

    def _params(self, offset: int) -> Mapping[str, object]:
        return {self._offset_param: offset, self._limit_param: self._limit}

    def __repr__(self) -> str:
        return f"OffsetPagination(limit={self._limit})"


class CursorPagination(Pagination):
    """Pages requested by a cursor returned in the previous page.

    `cursor` is the path to the cursor of the next page, an empty or null
    cursor ends the selection. `param` is the argument receiving it.
    """

    def __init__(self, cursor: FieldPath, param: str = "cursor") -> None:
        self._cursor = plain_steps(cursor, "CursorPagination.cursor")
        self._param = param

    def first_params(self) -> Mapping[str, object]:
        return {}

    def next_params(
        self,
        response: object,
        params: Mapping[str, object],
        received: int,
    ) -> Mapping[str, object] | None:
        cursor = read_field(repr(self), response, self._cursor)
        return {self._param: cursor} if cursor else None

    def __repr__(self) -> str:
        return f"CursorPagination(param={self._param!r})"


def read_field(owner: str, data: object, path: Sequence[str]) -> object:
    """Return the value at the path, `owner` is named in errors."""
    for step in path:
        data = read(data, step)
        if is_missing(data):
            raise ResponsePathError(owner, path, step)
    return data
