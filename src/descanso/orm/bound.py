from collections.abc import Awaitable, Callable
from typing import ParamSpec, Protocol, TypeVar

from descanso.api.builder_base import Transformer

_ParamSpec = ParamSpec("_ParamSpec")
_ResultT_co = TypeVar("_ResultT_co", covariant=True)


class SyncMethod(Protocol[_ParamSpec, _ResultT_co]):
    """Client method bound to a sync client."""

    def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> _ResultT_co:
        raise NotImplementedError

    def options(
        self,
        *transformers: Transformer,
    ) -> "SyncMethod[_ParamSpec, _ResultT_co]":
        """Return the method with additional transformers.

        They work as if they were added to the method decorator.
        The original method is not changed.
        """
        raise NotImplementedError


class AsyncMethod(Protocol[_ParamSpec, _ResultT_co]):
    """Client method bound to an async client."""

    def __call__(
        self,
        *args: _ParamSpec.args,
        **kwargs: _ParamSpec.kwargs,
    ) -> Awaitable[_ResultT_co]:
        raise NotImplementedError

    def options(
        self,
        *transformers: Transformer,
    ) -> "AsyncMethod[_ParamSpec, _ResultT_co]":
        """Return the method with additional transformers.

        They work as if they were added to the method decorator.
        The original method is not changed.
        """
        raise NotImplementedError


class BoundMethod:
    """Implementation of `SyncMethod` and `AsyncMethod`."""

    __slots__ = ("_call", "_options")

    def __init__(
        self,
        call: Callable[..., object],
        options: Callable[[tuple[Transformer, ...]], object],
    ) -> None:
        self._call = call
        self._options = options

    def __call__(self, *args: object, **kwargs: object) -> object:
        return self._call(*args, **kwargs)

    def options(self, *transformers: Transformer) -> object:
        return self._options(transformers)
