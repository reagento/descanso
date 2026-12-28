from __future__ import annotations

from inspect import Signature
from typing import Concatenate, Generic, ParamSpec, TypeVar, overload

from descanso.client import AsyncClient, SyncClient
from descanso.method_pipeline import MethodPipeline
from .bound_method import BoundAsyncMethod, BoundSyncMethod
from .call_arguments import CallArgumentsResolver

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
        self._argument_resolver = CallArgumentsResolver.from_callable(
            spec.func,
        )

    @property
    def signature(self) -> Signature:
        """Signature of the method including the client parameter.

        Positional-only parameters are accepted by name.
        """
        return self._argument_resolver.signature

    @property
    def spec(
        self,
    ) -> MethodPipeline[Concatenate[object, _MethodParamSpec], _MethodResultT]:
        return self._spec

    @overload
    def __get__(
        self,
        instance: SyncClient,
        owner: type | None = None,
    ) -> BoundSyncMethod[_MethodParamSpec, _MethodResultT]: ...

    @overload
    def __get__(
        self,
        instance: AsyncClient,
        owner: type | None = None,
    ) -> BoundAsyncMethod[_MethodParamSpec, _MethodResultT]: ...

    @overload
    def __get__(
        self,
        instance: None,
        owner: type | None = None,
    ) -> MethodBinder[_MethodParamSpec, _MethodResultT]: ...

    def __get__(
        self,
        instance: SyncClient | AsyncClient | None,
        owner: type | None = None,
    ) -> (
        MethodBinder[_MethodParamSpec, _MethodResultT]
        | BoundSyncMethod[_MethodParamSpec, _MethodResultT]
        | BoundAsyncMethod[_MethodParamSpec, _MethodResultT]
    ):
        if instance is None:
            return self
        if isinstance(instance, SyncClient):
            return BoundSyncMethod(
                self._spec,
                instance,
                self._argument_resolver,
            )
        if isinstance(instance, AsyncClient):
            return BoundAsyncMethod(
                self._spec,
                instance,
                self._argument_resolver,
            )
        raise TypeError
