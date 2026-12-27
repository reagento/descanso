from collections.abc import Awaitable, Callable, Iterator, Mapping, Sequence
from functools import partial
from typing import Generic, ParamSpec, Protocol, TypeVar, overload

from descanso.client import AsyncClient, SyncClient
from .errors import ConfigurationError, IncompletePageError
from .execution import RawCall, RawMethod, Steps, run_async, run_sync
from .method import MappedMethod
from .result import Collection, Result

_ParamSpec = ParamSpec("_ParamSpec")
_ResultT = TypeVar("_ResultT")
_ItemT = TypeVar("_ItemT")


class ResolvingMethod(RawMethod, Protocol):
    """Client method able to create its results from raw data."""

    @property
    def result_type(self) -> object:
        raise NotImplementedError

    def bind_arguments(
        self,
        args: tuple[object, ...],
        kwargs: Mapping[str, object],
    ) -> dict[str, object]:
        raise NotImplementedError

    def resolve(
        self,
        client: SyncClient | AsyncClient,
        raw: object,
        result_type: object,
    ) -> Steps[object]:
        raise NotImplementedError


class Loader(Generic[_ParamSpec, _ItemT]):
    """Loading of all items returned by a client method.

    Inside a mapper it fetches models by keys. As a client class attribute
    it returns all items of all pages, annotate it with the item type:
    ``get_all: Loader[[], Article] = loader(get_articles, result=...)``.
    """

    def __init__(
        self,
        method: ResolvingMethod,
        argument: str | None,
        batch_size: int | None,
        result: Result,
    ) -> None:
        self._method = method
        self._argument = argument
        self._batch_size = batch_size
        self._result = result

    def fetch(self, keys: Sequence[object]) -> Steps[list[object]]:
        """Fetch raw items matching any of the keys in batches."""
        if self._argument is None:
            message = "Loader without argument cannot fetch models by keys"
            raise ConfigurationError(message)
        return (yield from self._fetch_batches(self._argument, keys, {}))

    @overload
    def __get__(
        self,
        instance: SyncClient,
        owner: type | None = None,
    ) -> Callable[_ParamSpec, list[_ItemT]]: ...

    @overload
    def __get__(
        self,
        instance: AsyncClient,
        owner: type | None = None,
    ) -> Callable[_ParamSpec, Awaitable[list[_ItemT]]]: ...

    @overload
    def __get__(
        self,
        instance: None,
        owner: type | None = None,
    ) -> "Loader[_ParamSpec, _ItemT]": ...

    def __get__(
        self,
        instance: SyncClient | AsyncClient | None,
        owner: type | None = None,
    ) -> "Loader[_ParamSpec, _ItemT] | Callable[..., object]":
        if instance is None:
            return self
        if isinstance(instance, SyncClient):
            return partial(self._load_all_sync, instance)
        if isinstance(instance, AsyncClient):
            return partial(self._load_all_async, instance)
        raise TypeError

    def _load_all_sync(
        self,
        client: SyncClient,
        *args: object,
        **kwargs: object,
    ) -> object:
        return run_sync(client, self._load_all(client, args, kwargs))

    async def _load_all_async(
        self,
        client: AsyncClient,
        *args: object,
        **kwargs: object,
    ) -> object:
        return await run_async(client, self._load_all(client, args, kwargs))

    def _load_all(
        self,
        client: SyncClient | AsyncClient,
        args: tuple[object, ...],
        kwargs: Mapping[str, object],
    ) -> Steps[object]:
        arguments = self._method.bind_arguments(args, kwargs)
        items = yield from self._fetch_filtered(arguments)
        items_type = self._result.items_type(self._method.result_type)
        return (yield from self._method.resolve(client, items, items_type))

    def _fetch_filtered(
        self,
        arguments: dict[str, object],
    ) -> Steps[list[object]]:
        argument = self._argument
        if argument is None:
            return (yield from self._fetch_pages(arguments))
        keys = arguments.pop(argument, None)
        if not isinstance(keys, Sequence) or isinstance(keys, str | bytes):
            message = f"{argument!r} must be a sequence of keys"
            raise TypeError(message)
        return (yield from self._fetch_batches(argument, keys, arguments))

    def _fetch_batches(
        self,
        argument: str,
        keys: Sequence[object],
        filters: Mapping[str, object],
    ) -> Steps[list[object]]:
        items: list[object] = []
        for batch in _batches(list(dict.fromkeys(keys)), self._batch_size):
            items.extend(
                (yield from self._fetch_pages({**filters, argument: batch})),
            )
        return items

    def _fetch_pages(
        self,
        filters: Mapping[str, object],
    ) -> Steps[list[object]]:
        """Fetch all pages of a selection starting from the first one."""
        items: list[object] = []
        requested: list[Mapping[str, object]] = []
        params: Mapping[str, object] | None = self._result.first_params()
        while params is not None:
            arguments = self._method.bind_arguments((), {**filters, **params})
            if arguments in requested:
                message = f"Page {params} is requested again"
                raise IncompletePageError(message)
            requested.append(arguments)
            response = yield RawCall(self._method, arguments)
            page = self._result.extract(response, arguments)
            items.extend(page.items)
            params = page.next_params
        return items


@overload
def loader(
    method: MappedMethod[_ParamSpec, list[_ItemT]],
    argument: str | None = None,
    *,
    batch_size: int | None = None,
    result: None = None,
) -> Loader[_ParamSpec, _ItemT]: ...


@overload
def loader(
    method: MappedMethod[_ParamSpec, _ResultT],
    argument: str | None = None,
    *,
    batch_size: int | None = None,
    result: Result,
) -> Loader[_ParamSpec, _ItemT]: ...


def loader(
    method: MappedMethod[_ParamSpec, _ResultT],
    argument: str | None = None,
    *,
    batch_size: int | None = None,
    result: Result | None = None,
) -> Loader[_ParamSpec, _ItemT]:
    """Describe how to fetch all items returned by a client method.

    `argument` is the name of the method parameter receiving a list of keys,
    `batch_size` limits the number of keys per request.
    `result` describes where items are located in a response and how to
    request the next page. Without it the method must return a JSON array
    of all items and the item type is checked statically. With `result`
    annotate the client attribute with the item type.
    """
    if batch_size is not None and batch_size <= 0:
        message = "Batch size must be positive"
        raise ConfigurationError(message)
    if result is None:
        result = Collection()
    return Loader(method, argument, batch_size, result)


def _batches(
    keys: Sequence[object],
    size: int | None,
) -> Iterator[list[object]]:
    step = size or max(len(keys), 1)
    for start in range(0, len(keys), step):
        yield list(keys[start:start + step])
