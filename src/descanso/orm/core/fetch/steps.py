"""Sources and selects: what a method returns and how to call it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

from descanso.orm.core._access import read, write
from descanso.orm.core.declare.paths import Each, read_values
from descanso.orm.core.errors import (
    GroupingError,
    RepeatedPageError,
    ResponsePathError,
    UnexpectedDataError,
    UnexpectedValueError,
)
from descanso.orm.core.fetch.arguments import CallBuilder
from descanso.orm.core.fetch.keys import KeyArgument
from descanso.orm.core.fetch.pagination import Pagination, read_field

_ModelT_co = TypeVar("_ModelT_co", covariant=True)
_ResponseT = TypeVar("_ResponseT")


@dataclass(frozen=True)
class StepSpec(Generic[_ModelT_co]):
    """Method returning models of `model` or their keys.

    `call` builds arguments of the method, `by` maps keys of the model to
    arguments receiving their values. `pagination` describes pages of
    a selection, without it a selection is a single call.
    """

    name: str
    model: type[_ModelT_co]
    call: CallBuilder
    by: Mapping[str, KeyArgument]
    pagination: Pagination | None

    def count(self, response: object) -> int:
        """Return the number of items in the response for pagination."""
        raise NotImplementedError


@dataclass(frozen=True)
class SourceSpec(StepSpec[_ModelT_co]):
    """Method returning models, `path` leads to a model or a list."""

    path: tuple[str, ...]

    def count(self, response: object) -> int:
        return len(self.models(response))

    def models(self, response: object) -> list[_ModelT_co]:
        """Return models of the response located at `path`."""
        found = read_field(self.name, response, self.path)
        items = found if isinstance(found, list) else [found]
        models = []
        for item in items:
            if not isinstance(item, self.model):
                raise UnexpectedValueError(
                    self.name, self.path, self.model, item,
                )
            models.append(item)
        return models

    def with_models(
        self,
        response: _ResponseT,
        models: Sequence[object],
    ) -> _ResponseT:
        """Put models instead of the ones located at `path`.

        Lists are changed in place. Returns the response, or the model if
        the response is a single model.
        """
        if not self.path:
            return replace_models(response, models)
        parent = read_field(self.name, response, self.path[:-1])
        name = self.path[-1]
        found = read(parent, name)
        if isinstance(found, list):
            found[:] = models
        else:
            write(parent, name, models[0])
        return response


@dataclass(frozen=True)
class SelectSpec(StepSpec[_ModelT_co]):
    """Method returning keys of models of the next step.

    `keys` leads to the keys, `resolve_by` is the key of the next step,
    the primary key if it is None. `group_by` leads to values of the key
    of this step, one per key.
    """

    keys: tuple[str | Each, ...]
    group_by: tuple[str | Each, ...] | None
    resolve_by: str | None

    def count(self, response: object) -> int:
        return len(self.found_keys(response))

    def found_keys(self, response: object) -> list[object]:
        return read_values(response, self.keys, self.name)

    def groups(
        self,
        response: object,
        key: str,
    ) -> list[tuple[object, object]]:
        """Return pairs of a value of the key of this step and a found key.

        Values are read by `group_by`, one per found key.
        """
        if self.group_by is None:
            raise GroupingError(self.name, key)
        groups = read_values(response, self.group_by, self.name)
        found = self.found_keys(response)
        if len(groups) != len(found):
            raise GroupingError(self.name, key)
        return list(zip(groups, found, strict=True))


class NotComparableError(Exception):
    """Value cannot be compared reliably."""


PLAIN_TYPES = (str, bytes, int, float, bool, type(None))


MAX_SNAPSHOT_DEPTH = 32


def call_snapshot(call: tuple[list[object], dict[str, object]]) -> object:
    """Return a structure to compare calls, None if it is impossible.

    Only exact built-in plain values, lists, tuples and dicts are compared:
    other objects may change or compare in any way. Containers referenced
    twice and deep nesting are not compared either, so a snapshot costs
    one visit per container. Types are kept, so ``[]`` and ``{}`` differ.
    """
    try:
        return snapshot(call, set(), 0)
    except NotComparableError:
        return None


def snapshot(value: object, seen: set[int], depth: int) -> object:
    """Return a copy of the value, `seen` collects visited containers."""
    if type(value) in PLAIN_TYPES:
        return (type(value), value)
    if id(value) in seen or depth > MAX_SNAPSHOT_DEPTH:
        raise NotComparableError
    seen.add(id(value))
    if type(value) in (list, tuple) and isinstance(value, Sequence):
        return (type(value), tuple(
            snapshot(item, seen, depth + 1) for item in value
        ))
    if type(value) is dict and isinstance(value, Mapping):
        return (dict, tuple(
            (snapshot(name, seen, depth + 1), snapshot(item, seen, depth + 1))
            for name, item in value.items()
        ))
    raise NotComparableError


def replace_models(
    response: _ResponseT,
    models: Sequence[object],
) -> _ResponseT:
    """Replace items of a list or return the model instead of a model.

    Replacing models are checked by the loading plan, the check here keeps
    the type of the response.
    """
    if isinstance(response, list):
        response[:] = models
        return response
    model = models[0]
    if not isinstance(model, type(response)):
        raise UnexpectedDataError(type(response), model)
    return model


class PageReader:
    """Reading pages of a single selection, starting from the first.

    Call the method with arguments returned by `next_call()` and pass the
    response to `accept()` until there are no more calls. Passed arguments
    win over parameters of the first page, parameters of next pages replace
    the ones of the previous call.
    """

    def __init__(
        self,
        spec: StepSpec[object],
        arguments: Mapping[str, object],
    ) -> None:
        self.spec = spec
        pagination = spec.pagination
        params = {} if pagination is None else pagination.first_params()
        defaults = spec.call.inputs.defaults()
        self._pagination = pagination
        self._first = {**defaults, **params, **arguments}
        self._next: Mapping[str, object] | None = self._first
        self._requested: list[Mapping[str, object]] = []
        self._calls: list[object] = []

    def first_call(self) -> tuple[list[object], dict[str, object]]:
        """Return arguments of the first call without reading pages."""
        return self.spec.call.call(self._first)

    def next_call(self) -> tuple[list[object], dict[str, object]] | None:
        """Return positional and keyword arguments of the next call."""
        if self._next is None:
            return None
        arguments = self._next
        call = self.spec.call.call(arguments)
        snapshot = None if self._pagination is None else call_snapshot(call)
        if arguments in self._requested or (
            snapshot is not None and snapshot in self._calls
        ):
            raise RepeatedPageError(arguments)
        self._requested.append(arguments)
        if snapshot is not None:
            self._calls.append(snapshot)
        return call

    def accept(self, response: object) -> None:
        """Take the response to the last call."""
        if self._pagination is None:
            self._next = None
            return
        params = self._next_params(self._pagination, response)
        last = self._requested[-1]
        self._next = None if params is None else {**last, **params}

    def _next_params(
        self,
        pagination: Pagination,
        response: object,
    ) -> Mapping[str, object] | None:
        try:
            return pagination.next_params(
                response, self._requested[-1], self.spec.count(response),
            )
        except ResponsePathError as error:
            raise ResponsePathError(
                self.spec.name, error.path, error.step,
            ) from error
        except UnexpectedValueError as error:
            raise UnexpectedValueError(
                self.spec.name, error.path, error.expected, error.value,
            ) from error
