from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from .errors import ConfigurationError, IncompletePageError
from .raw import as_list, value_at
from .type_hints import type_at


class FieldPath:
    """Path inside a decoded response body, such as ``field.data.users``.

    Attribute access extends the path, start from the root ``field``.
    """

    __slots__ = ("_steps",)

    def __init__(self, steps: Sequence[str] = ()) -> None:
        object.__setattr__(self, "_steps", tuple(steps))

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError(name)

    def __delattr__(self, name: str) -> None:
        raise AttributeError(name)

    def __getattr__(self, name: str) -> "FieldPath":
        if name.startswith("_"):
            raise AttributeError(name)
        return FieldPath((*self._steps, name))

    def __iter__(self) -> Iterator[str]:
        return iter(self._steps)

    def __repr__(self) -> str:
        return ".".join(("field", *self._steps))


field = FieldPath()


@dataclass(frozen=True)
class ResultPage:
    """Items of a single response and parameters of the next request."""

    items: Sequence[object]
    next_params: Mapping[str, object] | None


class Result(Protocol):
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
    ) -> ResultPage:
        """Parse a decoded response body.

        `params` are all arguments of the request, including filters.
        """
        raise NotImplementedError

    def items_type(self, response_type: object) -> object:
        """Return the type of the item list by the method result type."""
        raise NotImplementedError


class Collection(Result):
    """Complete list of items located at `items` of a single response."""

    def __init__(self, items: FieldPath = field) -> None:
        self._items = tuple(items)

    def first_params(self) -> Mapping[str, object]:
        return {}

    def extract(
        self,
        response: object,
        params: Mapping[str, object],
    ) -> ResultPage:
        return ResultPage(as_list(value_at(response, self._items)), None)

    def items_type(self, response_type: object) -> object:
        return type_at(response_type, self._items)


class OffsetPagination(Result):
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
            message = "Page limit must be positive"
            raise ConfigurationError(message)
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
    ) -> ResultPage:
        items = as_list(value_at(response, self._items))
        total = value_at(response, self._total)
        offset = params[self._offset_param]
        if not isinstance(total, int) or not isinstance(offset, int):
            message = "Offset and total must be integers"
            raise TypeError(message)
        offset += len(items)
        if offset >= total:
            return ResultPage(items, None)
        if not items:
            message = f"Empty page at offset {offset} of {total} items"
            raise IncompletePageError(message)
        return ResultPage(items, self._params(offset))

    def items_type(self, response_type: object) -> object:
        return type_at(response_type, self._items)

    def _params(self, offset: int) -> Mapping[str, object]:
        return {self._offset_param: offset, self._limit_param: self._limit}
