from collections.abc import Awaitable, Callable
from typing import (
    Any,
    Concatenate,
    Generic,
    ParamSpec,
    TypeVar,
    overload,
)

from descanso.client import AsyncClient, SyncClient
from descanso.method_pipeline import MethodPipeline
from descanso.method_spec import MethodSpec
from .argument_binder import ArgumentBinder
from .bound_method import BoundAsyncMethod, BoundSyncMethod

_MethodResultT = TypeVar("_MethodResultT")
_MethodParamSpec = ParamSpec("_MethodParamSpec")


class MethodBinder(Generic[_MethodParamSpec, _MethodResultT]):
    def __init__(
        self,
        spec: MethodPipeline[
            Concatenate[object, _MethodParamSpec],
            _MethodResultT,
        ],
    ) -> None:
        self._spec = spec
        self._binder = ArgumentBinder.from_callable(spec.func)

    @property
    def spec(
        self,
    ) -> MethodSpec[Concatenate[Any, _MethodParamSpec], _MethodResultT]:
        return self._spec

    @overload
    def __get__(
        self,
        instance: SyncClient,
        owner: Any = None,
    ) -> Callable[_MethodParamSpec, _MethodResultT]: ...

    @overload
    def __get__(
        self,
        instance: AsyncClient,
        owner: Any = None,
    ) -> Callable[_MethodParamSpec, Awaitable[_MethodResultT]]: ...

    @overload
    def __get__(
        self,
        instance: None,
        owner: Any = None,
    ) -> MethodSpec[_MethodParamSpec, _MethodResultT]: ...

    def __get__(
        self,
        instance: Any,
        owner: Any = None,
    ) -> Any:
        if instance is None:
            return self
        elif isinstance(instance, SyncClient):
            return BoundSyncMethod(self._spec, instance, self._binder)
        elif isinstance(instance, AsyncClient):
            return BoundAsyncMethod(self._spec, instance, self._binder)
        else:
            raise TypeError
