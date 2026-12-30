"""Models in responses of a client method and pages of selections."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Generic, TypeVar

from descanso.orm.core._access import read, write
from descanso.orm.core.errors import (
    NonPositiveLimitError,
    RepeatedPageError,
    ResponsePathError,
    UnexpectedDataError,
    UnexpectedValueError,
)
from descanso.orm.core.fetch.arguments import CallSignature
from descanso.orm.core.fetch.pagination import Pagination, read_field

_ModelT = TypeVar("_ModelT")
_ResponseT = TypeVar("_ResponseT")


@dataclass(frozen=True)
class SourceSpec(Generic[_ModelT]):
    """Where models are located in responses of a method.

    `path` leads from a response to a model or a list of models, `by` maps
    fields of the model to arguments of the method receiving lists of
    values, `batch_size` limits the number of values per request.
    `pagination` describes pages of a selection, without it a selection
    is a single request.
    """

    name: str
    model: type[_ModelT]
    signature: CallSignature
    path: tuple[str, ...] = ()
    by: Mapping[str, str] | None = None
    batch_size: int | None = None
    pagination: Pagination | None = None

    def __post_init__(self) -> None:
        if self.batch_size is not None and self.batch_size <= 0:
            raise NonPositiveLimitError("batch_size", self.batch_size)

    def models(self, response: object) -> list[_ModelT]:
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

    def key_batches(
        self,
        argument: str,
        keys: Sequence[object],
    ) -> list[dict[str, object]]:
        """Split unique keys into arguments of requests."""
        unique = list(dict.fromkeys(keys))
        step = self.batch_size or max(len(unique), 1)
        return [
            {argument: unique[start:start + step]}
            for start in range(0, len(unique), step)
        ]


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


class PageReader(Generic[_ModelT]):
    """Reading pages of a single selection, starting from the first.

    Call the method with arguments returned by `next_call()` and pass the
    response to `accept()` until there are no more calls. Pages are read
    only if `paginate` is true and the source has pagination.
    """

    def __init__(
        self,
        spec: SourceSpec[_ModelT],
        arguments: Mapping[str, object],
        *,
        paginate: bool,
    ) -> None:
        self.spec = spec
        self._arguments = arguments
        self._pagination = spec.pagination if paginate else None
        self._params: Mapping[str, object] | None = (
            {} if self._pagination is None
            else self._pagination.first_params()
        )
        self._requested: list[dict[str, object]] = []

    def next_call(self) -> tuple[list[object], dict[str, object]] | None:
        """Return positional and keyword arguments of the next request."""
        if self._params is None:
            return None
        arguments = {**self._arguments, **self._params}
        if arguments in self._requested:
            raise RepeatedPageError(self._params)
        self._requested.append(arguments)
        return self.spec.signature.split(arguments)

    def accept(self, response: object) -> list[_ModelT]:
        """Take the response to the last call, return its models."""
        models = self.spec.models(response)
        if self._pagination is None:
            self._params = None
        else:
            self._params = self._next_params(
                self._pagination, response, len(models),
            )
        return models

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
