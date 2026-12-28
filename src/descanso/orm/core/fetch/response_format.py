from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from descanso.orm.core._records import as_list, value_at
from descanso.orm.core.declare.paths import FieldPath, field
from descanso.orm.core.errors import (
    EmptyPageError,
    NonPositiveLimitError,
    UnexpectedDataError,
)


@dataclass(frozen=True)
class ResponsePage:
    """Items of a single response and parameters of the next request."""

    items: Sequence[object]
    next_params: Mapping[str, object] | None


class ResponseFormat(Protocol):
    """Extraction of items from responses of a loader method.

    The loader starts each selection with `first_params()` and repeats
    requests with `next_params` of the extracted page until they are None.
    """

    def first_params(self) -> Mapping[str, object]:
        raise NotImplementedError

    def extract(
        self,
        response: object,
        params: Mapping[str, object],
    ) -> ResponsePage:
        """Parse a decoded response body.

        `params` are all arguments of the request, including filters.
        """
        raise NotImplementedError


class Collection(ResponseFormat):
    """Complete list of items located at `items` of a single response."""

    def __init__(self, items: FieldPath = field) -> None:
        self._items = tuple(items)

    def first_params(self) -> Mapping[str, object]:
        return {}

    def extract(
        self,
        response: object,
        params: Mapping[str, object],
    ) -> ResponsePage:
        return ResponsePage(as_list(value_at(response, self._items)), None)


class OffsetPagination(ResponseFormat):
    """Pages addressed by offset of the first item and their size.

    `items` and `total` are paths to the items of the page and the number of
    all items matching the filter. Both count the same units, the offset
    grows by the number of received items.
    """

    def __init__(
        self,
        limit: int,
        items: FieldPath,
        total: FieldPath,
        offset_param: str = "offset",
        limit_param: str = "limit",
    ) -> None:
        if limit <= 0:
            raise NonPositiveLimitError("limit", limit)
        self._limit = limit
        self._items = tuple(items)
        self._total = tuple(total)
        self._offset_param = offset_param
        self._limit_param = limit_param

    def first_params(self) -> Mapping[str, object]:
        return self._params(0)

    def extract(
        self,
        response: object,
        params: Mapping[str, object],
    ) -> ResponsePage:
        items = as_list(value_at(response, self._items))
        total = value_at(response, self._total)
        offset = params[self._offset_param]
        if not isinstance(total, int) or not isinstance(offset, int):
            raise UnexpectedDataError(
                int,
                total if isinstance(offset, int) else offset,
            )
        offset += len(items)
        if offset >= total:
            return ResponsePage(items, None)
        if not items:
            raise EmptyPageError(offset, total)
        return ResponsePage(items, self._params(offset))

    def _params(self, offset: int) -> Mapping[str, object]:
        return {self._offset_param: offset, self._limit_param: self._limit}
