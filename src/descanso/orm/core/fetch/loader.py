from collections.abc import Mapping, Sequence
from inspect import Parameter, getattr_static

from descanso.orm.core._records import FetchedRecord, fetched_records
from descanso.orm.core.errors import (
    KeyArgumentError,
    NonPositiveLimitError,
    RepeatedPageError,
    UnsupportedMethodError,
    VariadicArgumentsError,
)
from descanso.orm.core.fetch.prepared import MethodDescriptor, PreparedResponse
from descanso.orm.core.fetch.response_format import Collection, ResponseFormat


class Loader:
    """Fetching of all records returned by a client method.

    See `loader()` for parameters.
    """

    def __init__(
        self,
        method: MethodDescriptor,
        argument: str | None,
        batch_size: int | None,
        result: ResponseFormat,
        client: type | None,
    ) -> None:
        self.method = method
        self.client = client
        self.result = result
        self._argument = argument
        self._batch_size = batch_size
        parameters = list(method.signature.parameters.values())
        self._positional_only = [
            parameter.name
            for parameter in parameters[1:]
            if parameter.kind is Parameter.POSITIONAL_ONLY
        ]
        # positional-only parameters are bound by name and passed by position
        self._signature = method.signature.replace(parameters=[
            parameter.replace(kind=Parameter.POSITIONAL_OR_KEYWORD)
            if parameter.kind is Parameter.POSITIONAL_ONLY
            else parameter
            for parameter in parameters
        ])

    def attribute_in(self, cls: type) -> str | None:
        """Return the name of the method in the class.

        Returns None if the class does not have the method or overrides it.
        """
        for base in cls.__mro__:
            for name, value in vars(base).items():
                if value is self.method:
                    found = getattr_static(cls, name, None) is value
                    return name if found else None
        return None

    def bind_arguments(
        self,
        arguments: Mapping[str, object],
    ) -> dict[str, object]:
        """Return all keyword arguments of a call, excluding the client.

        Method defaults are applied, variadic positional arguments are not
        supported.
        """
        signature = self._signature
        bound = signature.bind_partial(None, **arguments)
        bound.apply_defaults()
        result: dict[str, object] = {}
        for name, value in list(bound.arguments.items())[1:]:
            kind = signature.parameters[name].kind
            if kind is Parameter.VAR_POSITIONAL and value:
                raise VariadicArgumentsError(name)
            if kind is Parameter.VAR_KEYWORD and isinstance(value, dict):
                result.update(value)
            elif kind is not Parameter.VAR_POSITIONAL:
                result[name] = value
        return result

    def call_arguments(
        self,
        arguments: Mapping[str, object],
    ) -> tuple[list[object], dict[str, object]]:
        """Split bound arguments into positional and keyword ones.

        Positional-only parameters of the method are passed by position.
        """
        positional = [arguments[name] for name in self._positional_only]
        keywords = {
            name: value
            for name, value in arguments.items()
            if name not in self._positional_only
        }
        return positional, keywords

    def readers_for_keys(self, keys: Sequence[object]) -> list["PageReader"]:
        """Return readers of records matching any of the keys.

        Keys are split into batches.
        """
        if self._argument is None:
            raise KeyArgumentError(self.method)
        unique = list(dict.fromkeys(keys))
        step = self._batch_size or max(len(unique), 1)
        return [
            PageReader(self, {self._argument: unique[start:start + step]})
            for start in range(0, len(unique), step)
        ]


def loader(
    method: MethodDescriptor,
    argument: str | None = None,
    *,
    batch_size: int | None = None,
    result: ResponseFormat | None = None,
    client: type | None = None,
) -> Loader:
    """Describe how to load models by a client method.

    `method` is a method of a client class, such as `Client.get_users`,
    created by a Descanso builder or by `many`. `argument` is the name of
    its parameter receiving a list of keys, `batch_size` limits the number
    of keys per request. `result` describes where records are located in
    a response and how to request the next page, by default the response
    is a list of all records. `client` is the class of the client to call
    the method on, it is needed if several client classes of a session
    contain the method.
    """
    if not isinstance(method, MethodDescriptor):
        raise UnsupportedMethodError(method)
    if batch_size is not None and batch_size <= 0:
        raise NonPositiveLimitError("batch_size", batch_size)
    return Loader(
        method,
        argument,
        batch_size,
        Collection() if result is None else result,
        client,
    )


class PageReader:
    """Reading all pages of a single selection, starting from the first.

    Prepare a response of the loader method with arguments returned by
    `next_call()` and pass it to `accept()` until there are no more calls,
    then use `records`.
    """

    def __init__(self, loader: Loader, filters: Mapping[str, object]):
        self.loader = loader
        self._filters = filters
        self._params: Mapping[str, object] | None = (
            loader.result.first_params()
        )
        self._requested: list[dict[str, object]] = []
        self.records: list[FetchedRecord] = []

    def next_call(self) -> tuple[list[object], dict[str, object]] | None:
        """Return positional and keyword arguments of the next request."""
        if self._params is None:
            return None
        arguments = self.loader.bind_arguments(
            {**self._filters, **self._params},
        )
        if arguments in self._requested:
            raise RepeatedPageError(self._params)
        self._requested.append(arguments)
        return self.loader.call_arguments(arguments)

    def accept(self, response: PreparedResponse[object]) -> None:
        """Take the response to the last call."""
        page = self.loader.result.extract(response.data, self._requested[-1])
        self.records.extend(fetched_records(page.items, response))
        self._params = page.next_params
