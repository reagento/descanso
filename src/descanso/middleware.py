"""Composition of processing steps and middleware wrapping them.

A step is a callable taking one input and returning a result. Middleware
is a callable taking the input and `call_next`, the wrapped step. It may
pass another input, return its own result, handle errors or call the step
again. In async clients steps and middleware return awaitables.

Use `AroundRequest` and `AroundResponse` to wrap a single transformer of
a method and `middleware` of a builder to wrap an HTTP attempt. Classes
implementing `DualMiddleware` work with sync and async clients.
"""

from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from functools import partial
from inspect import iscoroutinefunction, isfunction, ismethod
from typing import (
    Generic,
    Protocol,
    TypeAlias,
    TypeGuard,
    TypeVar,
    get_origin,
    get_type_hints,
    runtime_checkable,
)

from .exceptions import IncompatibleMiddlewareError
from .fields import FieldIn, FieldOut
from .method_spec import MethodSpec
from .request import BaseRequestTransformer, HttpRequest, RequestTransformer
from .response import (
    BaseResponseTransformer,
    HttpResponse,
    ResponseTransformer,
)

InputT = TypeVar("InputT")
OutputT = TypeVar("OutputT")
ValueT = TypeVar("ValueT")

Handler: TypeAlias = Callable[[InputT], OutputT]
Middleware: TypeAlias = Callable[[InputT, Handler[InputT, OutputT]], OutputT]
AsyncHandler: TypeAlias = Callable[[InputT], Awaitable[OutputT]]
AsyncMiddleware: TypeAlias = Callable[
    [InputT, AsyncHandler[InputT, OutputT]],
    Awaitable[OutputT],
]


@runtime_checkable
class DualMiddleware(Protocol[InputT, OutputT]):
    """Middleware working with both sync and async clients.

    Sync clients call it, async clients await `call_async()`.
    """

    def __call__(
        self,
        value: InputT,
        call_next: Handler[InputT, OutputT],
        /,
    ) -> OutputT:
        raise NotImplementedError

    async def call_async(
        self,
        value: InputT,
        call_next: AsyncHandler[InputT, OutputT],
        /,
    ) -> OutputT:
        raise NotImplementedError


@dataclass(frozen=True, slots=True)
class Around(Generic[InputT, OutputT]):
    """Step calling the middleware with the wrapped step as `call_next`.

    It works for sync and async steps alike. In `Around(Around(step, b), a)`
    `a` is entered first and exited last.
    """

    step: Handler[InputT, OutputT]
    middleware: Middleware[InputT, OutputT]

    def __call__(self, value: InputT) -> OutputT:
        return self.middleware(value, self.step)


@dataclass(frozen=True, slots=True)
class Pipeline(Generic[ValueT]):
    """Step passing the value through all steps in order."""

    steps: Sequence[Handler[ValueT, ValueT]]

    def __call__(self, value: ValueT) -> ValueT:
        for step in self.steps:
            value = step(value)
        return value


@dataclass(frozen=True, slots=True)
class AsyncPipeline(Generic[ValueT]):
    """Async step passing the value through all async steps in order."""

    steps: Sequence[AsyncHandler[ValueT, ValueT]]

    async def __call__(self, value: ValueT) -> ValueT:
        for step in self.steps:
            value = await step(value)
        return value


def is_async(
    middleware: Middleware[InputT, OutputT]
    | AsyncMiddleware[InputT, OutputT],
) -> TypeGuard[AsyncMiddleware[InputT, OutputT]]:
    """Check if the function or callable object is async."""
    return is_async_callable(middleware)


def is_async_callable(func: object) -> bool:
    """Check if the callable is `async def` or returns an awaitable."""
    while isinstance(func, partial):
        func = func.func
    if not (isfunction(func) or ismethod(func)):
        func = getattr(type(func), "__call__", None)  # noqa: B004
    return iscoroutinefunction(func) or returns_awaitable(func)


def returns_awaitable(func: object) -> bool:
    """Check if the function is annotated as returning an awaitable."""
    if not (isfunction(func) or ismethod(func)):
        return False
    returned = get_type_hints(func).get("return")
    origin = get_origin(returned) or returned
    return isinstance(origin, type) and issubclass(origin, Awaitable)


def is_sync(
    middleware: Middleware[InputT, OutputT]
    | AsyncMiddleware[InputT, OutputT],
) -> TypeGuard[Middleware[InputT, OutputT]]:
    return not is_async(middleware)


def wrap(
    step: Handler[InputT, OutputT],
    middleware: Sequence[Middleware[InputT, OutputT]],
) -> Handler[InputT, OutputT]:
    """Wrap the step, the first middleware is the outermost one."""
    for item in reversed(middleware):
        step = Around(step, item)
    return step


class AroundRequest(BaseRequestTransformer):
    """Request transformer wrapped with sync middleware.

    Async middleware is rejected.

    The middleware gets the request and `call_next` applying the
    transformer, fields of the transformer are kept.
    """

    def __init__(
        self,
        transformer: RequestTransformer,
        middleware: Middleware[HttpRequest, HttpRequest],
    ) -> None:
        if is_async(middleware):
            raise IncompatibleMiddlewareError(repr(transformer), middleware)
        self.transformer = transformer
        self.middleware = middleware

    def transform_fields(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
    ) -> Sequence[FieldOut]:
        return self.transformer.transform_fields(spec, fields_in, fields_out)

    def transform_request(
        self,
        spec: MethodSpec,
        request: HttpRequest,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
    ) -> HttpRequest:
        call_next = partial(
            _transform_request,
            self.transformer,
            spec,
            fields_in,
            fields_out,
            data,
        )
        return self.middleware(request, call_next)

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}"
            f"({self.transformer!r}, {self.middleware!r})"
        )


class AroundResponse(BaseResponseTransformer):
    """Response transformer wrapped with sync middleware.

    Async middleware is rejected.

    The middleware gets the response and `call_next` applying the
    transformer. Fields and the need of the response body are kept.
    """

    def __init__(
        self,
        transformer: ResponseTransformer,
        middleware: Middleware[HttpResponse, HttpResponse],
    ) -> None:
        if is_async(middleware):
            raise IncompatibleMiddlewareError(repr(transformer), middleware)
        self.transformer = transformer
        self.middleware = middleware

    def need_response_body(self, response: HttpResponse) -> bool:
        return self.transformer.need_response_body(response)

    def transform_fields(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
    ) -> Sequence[FieldOut]:
        return self.transformer.transform_fields(spec, fields_in, fields_out)

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        call_next = partial(
            self.transformer.transform_response,
            spec,
            fields_in,
            fields_out,
            data,
            request,
        )
        return self.middleware(response, call_next)

    def __repr__(self) -> str:
        return (
            f"{self.__class__.__name__}"
            f"({self.transformer!r}, {self.middleware!r})"
        )


def _transform_request(
    transformer: RequestTransformer,
    spec: MethodSpec,
    fields_in: Sequence[FieldIn],
    fields_out: Sequence[FieldOut],
    data: dict[str, object],
    request: HttpRequest,
) -> HttpRequest:
    """Apply the transformer, the request is the last argument."""
    return transformer.transform_request(
        spec, request, fields_in, fields_out, data,
    )
