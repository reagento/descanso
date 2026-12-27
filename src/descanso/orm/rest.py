from collections.abc import Awaitable, Callable
from functools import partial
from typing import Concatenate, ParamSpec, TypeVar, overload

from descanso.api.builder_base import Transformer, UrlSrc, url_transformer
from descanso.api.rest import BuilderParams, RestBuilder
from descanso.transformers.request import Method
from descanso.typing_compat import Unpack
from .method import MappedMethod
from .registry import Registry

_MethodResultT = TypeVar("_MethodResultT")
_MethodParamSpec = ParamSpec("_MethodParamSpec")
_SelfT = TypeVar("_SelfT")


class OrmRestBuilder(RestBuilder):
    """RestBuilder creating methods which load relationships of results.

    Model creation is postponed until relationships are loaded, so client
    response transformers receive decoded data of mapped results.
    """

    def __init__(
        self,
        *transformers: Transformer,
        registry: Registry,
        **params: Unpack[BuilderParams],
    ) -> None:
        super().__init__(*transformers, **params)
        self.registry = registry
        # transformers of the last `with_params()`, such as a decorator
        self._own_transformers = 0

    def with_params(
        self,
        *transformers: Transformer,
        **params: Unpack[BuilderParams],
    ) -> "OrmRestBuilder":
        builder = OrmRestBuilder(
            *transformers,
            *self.transformers,
            registry=self.registry,
            **(self.params | params),
        )
        builder._own_transformers = len(transformers)
        return builder

    def get(
        self,
        url: UrlSrc,
        *transformers: Transformer,
        **params: Unpack[BuilderParams],
    ) -> "OrmRestBuilder":
        return self._route("GET", url, transformers, params)

    def post(
        self,
        url: UrlSrc,
        *transformers: Transformer,
        **params: Unpack[BuilderParams],
    ) -> "OrmRestBuilder":
        return self._route("POST", url, transformers, params)

    def put(
        self,
        url: UrlSrc,
        *transformers: Transformer,
        **params: Unpack[BuilderParams],
    ) -> "OrmRestBuilder":
        return self._route("PUT", url, transformers, params)

    def patch(
        self,
        url: UrlSrc,
        *transformers: Transformer,
        **params: Unpack[BuilderParams],
    ) -> "OrmRestBuilder":
        return self._route("PATCH", url, transformers, params)

    def delete(
        self,
        url: UrlSrc,
        *transformers: Transformer,
        **params: Unpack[BuilderParams],
    ) -> "OrmRestBuilder":
        return self._route("DELETE", url, transformers, params)

    @overload
    def __call__(
        self,
        func: Callable[
            Concatenate[_SelfT, _MethodParamSpec],
            Awaitable[_MethodResultT],
        ],
    ) -> MappedMethod[_MethodParamSpec, _MethodResultT]: ...

    @overload
    def __call__(
        self,
        func: Callable[Concatenate[_SelfT, _MethodParamSpec], _MethodResultT],
    ) -> MappedMethod[_MethodParamSpec, _MethodResultT]: ...

    def __call__(  # type: ignore[misc]  # same as RestBuilder
        self,
        func: Callable[Concatenate[_SelfT, _MethodParamSpec], _MethodResultT],
    ) -> MappedMethod[_MethodParamSpec, _MethodResultT]:
        raw_params = self.params | BuilderParams(response_body_loader=None)
        return MappedMethod(
            spec=RestBuilder(*self.transformers, **raw_params)(func).spec,
            plain=RestBuilder(*self.transformers, **self.params)(func),
            registry=self.registry,
            loader=self.params.get("response_body_loader"),
            rebuild=partial(self._with_transformers, func),
        )

    def _with_transformers(
        self,
        func: Callable[Concatenate[_SelfT, _MethodParamSpec], _MethodResultT],
        transformers: tuple[Transformer, ...],
    ) -> MappedMethod[_MethodParamSpec, _MethodResultT]:
        """Rebuild the method as if transformers ended its decorator."""
        own = self._own_transformers
        builder = OrmRestBuilder(
            *self.transformers[:own],
            *transformers,
            *self.transformers[own:],
            registry=self.registry,
            **self.params,
        )
        builder._own_transformers = own + len(transformers)
        return builder(func)

    def _route(
        self,
        method: str,
        url: UrlSrc,
        transformers: tuple[Transformer, ...],
        params: BuilderParams,
    ) -> "OrmRestBuilder":
        return self.with_params(
            url_transformer(url),
            Method(method),
            *transformers,
            **params,
        )
