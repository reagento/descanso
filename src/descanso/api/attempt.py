"""One HTTP attempt: sending a request and processing its response.

Transformers are applied in order. The body is read once per attempt,
before the first transformer needing it, or before all of them when the
response is prepared for later completion.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from descanso.client import AsyncClient, BaseClient, SyncClient
from descanso.exceptions import HttpStatusError, IncompatibleMiddlewareError
from descanso.method_pipeline import MethodPipeline
from descanso.middleware import (
    AsyncMiddleware,
    DualMiddleware,
    Middleware,
    is_async,
    is_async_callable,
    is_sync,
    wrap,
)
from descanso.request import HttpRequest, is_repeatable
from descanso.response import HttpResponse, ResponseTransformer


def run_attempt(
    pipeline: MethodPipeline,
    client: SyncClient,
    transformers: Sequence[ResponseTransformer],
    arguments: dict[str, object],
    request: HttpRequest,
    *,
    read_first: bool,
) -> HttpResponse:
    """Send the request, process the response and release it."""
    with client.send_request(request) as transport:
        loaded = read_first
        if loaded:
            transport.load_body()
        response: HttpResponse = transport
        for transformer in transformers:
            if not loaded and transformer.need_response_body(response):
                transport.load_body()
                loaded = True
            response = transformer.transform_response(
                pipeline,
                pipeline.fields_in,
                pipeline.fields_out,
                arguments,
                request,
                response,
            )
        return response


async def arun_attempt(
    pipeline: MethodPipeline,
    client: AsyncClient,
    transformers: Sequence[ResponseTransformer],
    arguments: dict[str, object],
    request: HttpRequest,
    *,
    read_first: bool,
) -> HttpResponse:
    """Send the request, process the response and release it."""
    async with client.asend_request(request) as transport:
        loaded = read_first
        if loaded:
            await transport.aload_body()
        response: HttpResponse = transport
        for transformer in transformers:
            if not loaded and transformer.need_response_body(response):
                await transport.aload_body()
                loaded = True
            response = transformer.transform_response(
                pipeline,
                pipeline.fields_in,
                pipeline.fields_out,
                arguments,
                request,
                response,
            )
        return response


@dataclass(slots=True)
class BaseExchange:
    """HTTP attempt as a step wrapped by middleware.

    Middleware may change or replace the request and call the step several
    times. A status check error of the sent request gets `repeatable` as it
    was before sending, `request_of()` returns the request of a response
    with extras as they were after the attempt.
    """

    pipeline: MethodPipeline
    transformers: Sequence[ResponseTransformer]
    arguments: dict[str, object]
    read_first: bool
    sent: list[tuple[HttpResponse, HttpRequest]] = field(
        default_factory=list,
        init=False,
    )

    def request_of(self, response: HttpResponse) -> HttpRequest | None:
        for sent_response, request in self.sent:
            if sent_response is response:
                return request
        return None

    def _sent(self, request: HttpRequest, response: HttpResponse) -> None:
        # middleware may change extras later, completion uses these ones
        snapshot = replace(request, extras=[*request.extras])
        self.sent.append((response, snapshot))


def mark_repeatable(
    error: HttpStatusError,
    request: HttpRequest,
    *,
    repeatable: bool,
) -> None:
    """Store if the request rejected by its status check was repeatable."""
    if error.request is request:
        error.repeatable = repeatable


@dataclass(slots=True)
class Exchange(BaseExchange):
    client: SyncClient = field(kw_only=True)

    def __call__(self, request: HttpRequest) -> HttpResponse:
        repeatable = is_repeatable(request)
        try:
            response = run_attempt(
                self.pipeline,
                self.client,
                self.transformers,
                self.arguments,
                request,
                read_first=self.read_first,
            )
        except HttpStatusError as error:
            mark_repeatable(error, request, repeatable=repeatable)
            raise
        self._sent(request, response)
        return response


@dataclass(slots=True)
class AsyncExchange(BaseExchange):
    client: AsyncClient = field(kw_only=True)

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        repeatable = is_repeatable(request)
        try:
            response = await arun_attempt(
                self.pipeline,
                self.client,
                self.transformers,
                self.arguments,
                request,
                read_first=self.read_first,
            )
        except HttpStatusError as error:
            mark_repeatable(error, request, repeatable=repeatable)
            raise
        self._sent(request, response)
        return response


def fetch(
    pipeline: MethodPipeline,
    client: SyncClient,
    request: HttpRequest,
    arguments: dict[str, object],
    *,
    prepare: bool,
) -> tuple[HttpRequest, HttpResponse]:
    """Send the request wrapped with middleware of the method.

    Return the processed response and its request. Prepared responses are
    read at once and the result loader is skipped.
    """
    transformers = response_transformers(pipeline, client, prepare=prepare)
    if not pipeline.middleware:
        response = run_attempt(
            pipeline, client, transformers, arguments, request,
            read_first=prepare,
        )
        return request, response
    middleware = sync_middleware(pipeline)
    exchange = Exchange(
        pipeline, transformers, arguments, prepare, client=client,
    )
    response = wrap(exchange, middleware)(request)
    return exchange.request_of(response) or request, response


async def afetch(
    pipeline: MethodPipeline,
    client: AsyncClient,
    request: HttpRequest,
    arguments: dict[str, object],
    *,
    prepare: bool,
) -> tuple[HttpRequest, HttpResponse]:
    """Send the request wrapped with middleware of the method.

    Return the processed response and its request. Prepared responses are
    read at once and the result loader is skipped.
    """
    transformers = response_transformers(pipeline, client, prepare=prepare)
    if not pipeline.middleware:
        response = await arun_attempt(
            pipeline, client, transformers, arguments, request,
            read_first=prepare,
        )
        return request, response
    middleware = async_middleware(pipeline)
    exchange = AsyncExchange(
        pipeline, transformers, arguments, prepare, client=client,
    )
    response = await wrap(exchange, middleware)(request)
    return exchange.request_of(response) or request, response


def sync_middleware(
    pipeline: MethodPipeline,
) -> list[Middleware[HttpRequest, HttpResponse]]:
    """Return middleware of the method for sync clients."""
    selected = []
    for item in pipeline.middleware:
        if not is_sync(item):
            raise IncompatibleMiddlewareError(pipeline.name, item)
        selected.append(item)
    return selected


def async_middleware(
    pipeline: MethodPipeline,
) -> list[AsyncMiddleware[HttpRequest, HttpResponse]]:
    """Return middleware of the method for async clients.

    Middleware working with both kinds of clients is used in async mode.
    """
    selected: list[AsyncMiddleware[HttpRequest, HttpResponse]] = []
    for item in pipeline.middleware:
        if isinstance(item, DualMiddleware) and is_async_callable(
            item.call_async,
        ):
            selected.append(item.call_async)
        elif is_async(item):
            selected.append(item)
        else:
            raise IncompatibleMiddlewareError(pipeline.name, item)
    return selected


def response_transformers(
    pipeline: MethodPipeline,
    client: BaseClient,
    *,
    prepare: bool,
) -> Sequence[ResponseTransformer]:
    """Return transformers of the method and the client in order.

    The result loader follows transformers of the method unless the
    response is prepared.
    """
    loader = pipeline.result_loader
    own: Sequence[ResponseTransformer] = pipeline.response_transformers
    if loader is not None and not prepare:
        own = (*own, loader)
    if not client.response_transformers:
        return own
    return (*own, *client.response_transformers)
