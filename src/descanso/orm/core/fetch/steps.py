"""Sources and selects: what a method returns and how to call it."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Generic, TypeVar

from descanso.orm.core._access import read, write
from descanso.orm.core._key import Key
from descanso.orm.core.declare.paths import (
    Each,
    key_value,
    read_values,
    step_name,
)
from descanso.orm.core.errors import (
    GroupingError,
    KeyValueError,
    RepeatedPageError,
    ResponsePathError,
    UnexpectedDataError,
    UnexpectedValueError,
)
from descanso.orm.core.fetch.arguments import CallSignature
from descanso.orm.core.fetch.keys import KeyArgument
from descanso.orm.core.fetch.pagination import Pagination, read_field

_ModelT_co = TypeVar("_ModelT_co", covariant=True)
_ResponseT = TypeVar("_ResponseT")


@dataclass(frozen=True)
class StepSpec(Generic[_ModelT_co]):
    """Method returning models of `model` or their keys.

    `signature` binds arguments of the method, `by` maps keys of the model to
    arguments receiving their values. `pagination` describes pages of
    a selection, without it a selection is a single call.
    """

    name: str
    model: type[_ModelT_co]
    signature: CallSignature
    by: Mapping[Key, KeyArgument]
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
    resolve_by: Key | None

    def count(self, response: object) -> int:
        return len(self.found_keys(response))

    def found_keys(self, response: object) -> list[object]:
        """Return keys of `resolve_by`, tuples for a composite key."""
        keys = read_values(response, self.keys, self.name)
        if self.resolve_by is None:
            return keys
        return self._key_values(keys, self.resolve_by, self.keys)

    def groups(
        self,
        response: object,
        key: Key,
    ) -> list[tuple[object, object]]:
        """Return pairs of a value of the key of this step and a found key.

        Values are read by `group_by`, one per found key.
        """
        if self.group_by is None:
            raise GroupingError(self.name, key)
        groups = self._key_values(
            read_values(response, self.group_by, self.name),
            key,
            self.group_by,
        )
        found = self.found_keys(response)
        if len(groups) != len(found):
            raise GroupingError(self.name, key)
        return list(zip(groups, found, strict=True))

    def _key_values(
        self,
        values: Sequence[object],
        key: Key,
        path: tuple[str | Each, ...],
    ) -> list[object]:
        """Return values of the key read by the path of this step."""
        try:
            return [key_value(value, key) for value in values]
        except KeyValueError as error:
            place = ".".join(("field", *map(step_name, path)))
            raise replace(error, place=f"{self.name} {place}") from None


def replace_models(
    response: _ResponseT,
    models: Sequence[object],
) -> _ResponseT:
    """Replace items of a list or return the model instead of a model.

    Fails if the returned model has another class than the response.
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
        defaults = spec.signature.defaults()
        self._pagination = pagination
        self._first = {**defaults, **params, **arguments}
        self._next: Mapping[str, object] | None = self._first
        self._requested: list[Mapping[str, object]] = []

    def first_call(self) -> tuple[list[object], dict[str, object]]:
        """Return arguments of the first call without reading pages."""
        return self.spec.signature.split(self._first)

    def next_call(self) -> tuple[list[object], dict[str, object]] | None:
        """Return positional and keyword arguments of the next call."""
        if self._next is None:
            return None
        arguments = self._next
        if arguments in self._requested:
            raise RepeatedPageError(arguments)
        self._requested.append(arguments)
        return self.spec.signature.split(arguments)

    def accept(self, response: object, received: int | None = None) -> None:
        """Take the response to the last call.

        `received` is the number of its items, models of a source or keys
        of a select. It is counted if needed when it is not passed.
        """
        if self._pagination is None:
            self._next = None
            return
        if received is None:
            received = self.spec.count(response)
        params = self._next_params(self._pagination, response, received)
        last = self._requested[-1]
        self._next = None if params is None else {**last, **params}

    def _next_params(
        self,
        pagination: Pagination,
        response: object,
        received: int,
    ) -> Mapping[str, object] | None:
        try:
            return pagination.next_params(
                response, self._requested[-1], received,
            )
        except ResponsePathError as error:
            raise ResponsePathError(
                self.spec.name, error.path, error.step,
            ) from error
        except UnexpectedValueError as error:
            raise UnexpectedValueError(
                self.spec.name, error.path, error.expected, error.value,
            ) from error
