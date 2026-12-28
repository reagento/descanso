"""Methods of clients other than Descanso usable by sessions."""

from collections.abc import Awaitable, Callable
from functools import partial
from inspect import iscoroutinefunction, signature
from types import GenericAlias
from typing import (
    Concatenate,
    Generic,
    ParamSpec,
    TypeGuard,
    TypeVar,
    get_args,
    get_origin,
    get_type_hints,
    overload,
)

from descanso.orm.core.fetch.batch import Batch
from descanso.orm.core.fetch.prepared import PreparedResponse

_ResultT = TypeVar("_ResultT")
_ClientT = TypeVar("_ClientT")
_ParamSpec = ParamSpec("_ParamSpec")


class SyncBatchMethod(Generic[_ClientT, _ParamSpec, _ResultT]):
    """Sync client method created by `many`."""

    def __init__(
        self,
        func: Callable[
            Concatenate[_ClientT, _ParamSpec],
            PreparedResponse[_ResultT],
        ],
    ) -> None:
        self.func = func
        self.signature = signature(func)
        self.result_type = declared_result(func)

    @overload
    def __get__(
        self,
        instance: None,
        owner: type | None = None,
    ) -> "SyncBatchMethod[_ClientT, _ParamSpec, _ResultT]": ...

    @overload
    def __get__(
        self,
        instance: _ClientT,
        owner: type | None = None,
    ) -> "BoundSyncBatchMethod[_ParamSpec, _ResultT]": ...

    def __get__(
        self,
        instance: _ClientT | None,
        owner: type | None = None,
    ) -> object:
        if instance is None:
            return self
        return BoundSyncBatchMethod(
            partial(self.func, instance),
            self.result_type,
        )


class BoundSyncBatchMethod(Generic[_ParamSpec, _ResultT]):
    """Method of a client instance, call it to get the complete result."""

    def __init__(
        self,
        prepare: Callable[_ParamSpec, PreparedResponse[_ResultT]],
        result_type: object,
    ) -> None:
        self._prepare = prepare
        self.result_type = result_type

    def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        return self.prepare(*args, **kwargs).complete()

    def prepare(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> PreparedResponse[_ResultT]:
        return self._prepare(*args, **kwargs)


class AsyncBatchMethod(Generic[_ClientT, _ParamSpec, _ResultT]):
    """Async client method created by `many`."""

    def __init__(
        self,
        func: Callable[
            Concatenate[_ClientT, _ParamSpec],
            Awaitable[PreparedResponse[_ResultT]],
        ],
    ) -> None:
        self.func = func
        self.signature = signature(func)
        self.result_type = declared_result(func)

    @overload
    def __get__(
        self,
        instance: None,
        owner: type | None = None,
    ) -> "AsyncBatchMethod[_ClientT, _ParamSpec, _ResultT]": ...

    @overload
    def __get__(
        self,
        instance: _ClientT,
        owner: type | None = None,
    ) -> "BoundAsyncBatchMethod[_ParamSpec, _ResultT]": ...

    def __get__(
        self,
        instance: _ClientT | None,
        owner: type | None = None,
    ) -> object:
        if instance is None:
            return self
        return BoundAsyncBatchMethod(
            partial(self.func, instance),
            self.result_type,
        )


class BoundAsyncBatchMethod(Generic[_ParamSpec, _ResultT]):
    """Method of a client instance, await a call to get the result."""

    def __init__(
        self,
        prepare: Callable[_ParamSpec, Awaitable[PreparedResponse[_ResultT]]],
        result_type: object,
    ) -> None:
        self._prepare = prepare
        self.result_type = result_type

    async def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT:
        prepared = await self.prepare(*args, **kwargs)
        return prepared.complete()

    async def prepare(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> PreparedResponse[_ResultT]:
        return await self._prepare(*args, **kwargs)


@overload
def many(
    func: Callable[
        Concatenate[_ClientT, _ParamSpec],
        Awaitable[PreparedResponse[_ResultT]],
    ],
) -> AsyncBatchMethod[_ClientT, _ParamSpec, _ResultT]: ...


@overload
def many(
    func: Callable[
        Concatenate[_ClientT, _ParamSpec],
        PreparedResponse[_ResultT],
    ],
) -> SyncBatchMethod[_ClientT, _ParamSpec, _ResultT]: ...


def many(
    func: Callable[
        Concatenate[_ClientT, _ParamSpec],
        PreparedResponse[_ResultT],
    ]
    | Callable[
        Concatenate[_ClientT, _ParamSpec],
        Awaitable[PreparedResponse[_ResultT]],
    ],
) -> (
    AsyncBatchMethod[_ClientT, _ParamSpec, _ResultT]
    | SyncBatchMethod[_ClientT, _ParamSpec, _ResultT]
):
    """Make a method of any client usable by sessions.

    The method returns `Batch` or another `PreparedResponse`, annotate it
    as `-> Batch[Model]` to load relationships of its result in sessions.
    A direct call returns the complete result, such as `list[Model]`.
    """
    if is_async_method(func):
        return AsyncBatchMethod(func)
    # not an async method, mypy narrows only the positive branch
    return SyncBatchMethod(func)  # type: ignore[arg-type]


def is_async_method(
    func: Callable[
        Concatenate[_ClientT, _ParamSpec],
        PreparedResponse[_ResultT],
    ]
    | Callable[
        Concatenate[_ClientT, _ParamSpec],
        Awaitable[PreparedResponse[_ResultT]],
    ],
) -> TypeGuard[
    Callable[
        Concatenate[_ClientT, _ParamSpec],
        Awaitable[PreparedResponse[_ResultT]],
    ]
]:
    """Check if the method is `async def` or is annotated as awaitable."""
    returned = get_type_hints(func).get("return")
    return iscoroutinefunction(func) or is_awaitable_type(returned)


def is_awaitable_type(type_: object) -> bool:
    """Check if the type is awaitable, such as `Task[T]` or its subclass."""
    origin = get_origin(type_) or type_
    return isinstance(origin, type) and issubclass(origin, Awaitable)


def declared_result(func: Callable[..., object]) -> object:
    """Return `list[Model]` for methods annotated as returning a batch."""
    returned = get_type_hints(func).get("return")
    if is_awaitable_type(returned):
        arguments = get_args(returned)
        returned = arguments[-1] if arguments else None
    if get_origin(returned) is Batch:
        return GenericAlias(list, get_args(returned))
    return object

