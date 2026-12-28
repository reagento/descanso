from typing import Concatenate, Generic, ParamSpec, TypeVar

from descanso.client import (
    AsyncClient,
    AsyncResponseWrapper,
    BaseClient,
    SyncClient,
    SyncResponseWrapper,
)
from descanso.method_pipeline import MethodPipeline
from descanso.request import HttpRequest
from descanso.response import HttpResponse
from .call_arguments import CallArgumentsResolver
from .prepared_response import PreparedResponse

_MethodResultT = TypeVar("_MethodResultT")
_MethodParamSpec = ParamSpec("_MethodParamSpec")


def make_request(
    client: BaseClient,
    pipeline: MethodPipeline[_MethodParamSpec, _MethodResultT],
    args: dict[str, object],
) -> HttpRequest:
    request = HttpRequest()
    for transformer in pipeline.request_transformers:
        request = transformer.transform_request(
            pipeline,
            request,
            pipeline.fields_in,
            pipeline.fields_out,
            args,
        )
    for transformer in client.request_transformers:
        request = transformer.transform_request(
            pipeline,
            request,
            pipeline.fields_in,
            pipeline.fields_out,
            args,
        )
    return request


def make_response_sync(
    client: BaseClient,
    pipeline: MethodPipeline[_MethodParamSpec, _MethodResultT],
    request: HttpRequest,
    response: SyncResponseWrapper,
    args: dict[str, object],
    *,
    load_result: bool = True,
) -> HttpResponse:
    """Return the response processed by transformers.

    The body is loaded first if `load_result` is false: prepared data must
    stay available after the response is released.
    """
    current: HttpResponse = response
    loaded = not load_result
    if loaded:
        response.load_body()
    for transformer in pipeline.response_transformers:
        if not loaded and transformer.need_response_body(current):
            response.load_body()
            loaded = True
        current = transformer.transform_response(
            pipeline,
            pipeline.fields_in,
            pipeline.fields_out,
            args,
            request,
            current,
        )
    loader = pipeline.result_loader
    if load_result and loader is not None:
        current = loader.transform_response(
            pipeline,
            pipeline.fields_in,
            pipeline.fields_out,
            args,
            request,
            current,
        )
    for transformer in client.response_transformers:
        if not loaded and transformer.need_response_body(current):
            response.load_body()
            loaded = True
        current = transformer.transform_response(
            pipeline,
            pipeline.fields_in,
            pipeline.fields_out,
            args,
            request,
            current,
        )
    return current


async def make_response_async(
    client: BaseClient,
    pipeline: MethodPipeline[_MethodParamSpec, _MethodResultT],
    request: HttpRequest,
    response: AsyncResponseWrapper,
    args: dict[str, object],
    *,
    load_result: bool = True,
) -> HttpResponse:
    """Return the response processed by transformers.

    The body is loaded first if `load_result` is false: prepared data must
    stay available after the response is released.
    """
    current: HttpResponse = response
    loaded = not load_result
    if loaded:
        await response.aload_body()
    for transformer in pipeline.response_transformers:
        if not loaded and transformer.need_response_body(current):
            await response.aload_body()
            loaded = True
        current = transformer.transform_response(
            pipeline,
            pipeline.fields_in,
            pipeline.fields_out,
            args,
            request,
            current,
        )
    loader = pipeline.result_loader
    if load_result and loader is not None:
        current = loader.transform_response(
            pipeline,
            pipeline.fields_in,
            pipeline.fields_out,
            args,
            request,
            current,
        )
    for transformer in client.response_transformers:
        if not loaded and transformer.need_response_body(current):
            await response.aload_body()
            loaded = True
        current = transformer.transform_response(
            pipeline,
            pipeline.fields_in,
            pipeline.fields_out,
            args,
            request,
            current,
        )
    return current


def need_response_body(
    pipeline: MethodPipeline[_MethodParamSpec, _MethodResultT],
    response: HttpResponse,
) -> bool:
    for transformer in pipeline.response_transformers:
        if transformer.need_response_body(response):
            return True
    return False


class BoundSyncMethod(Generic[_MethodParamSpec, _MethodResultT]):
    """Method of a sync client.

    Call it to get the result. `prepare()` returns decoded data and creates
    the result later, after the response is released.
    """

    __slots__ = ("_argument_resolver", "_client", "_pipeline")

    def __init__(
        self,
        pipeline: MethodPipeline[
            Concatenate[object, _MethodParamSpec],
            _MethodResultT,
        ],
        client: SyncClient,
        argument_resolver: CallArgumentsResolver,
    ) -> None:
        self._pipeline = pipeline
        self._client = client
        self._argument_resolver = argument_resolver

    @property
    def result_type(self) -> object:
        """Declared type of the result."""
        return self._pipeline.result_type

    def __call__(
        self,
        *args: _MethodParamSpec.args,
        **kwargs: _MethodParamSpec.kwargs,
    ) -> _MethodResultT:
        arguments = self._argument_resolver.resolve(
            (self._client, *args),
            kwargs,
        )
        request = make_request(self._client, self._pipeline, arguments)
        with self._client.send_request(request) as response:
            result: _MethodResultT = make_response_sync(
                self._client,
                self._pipeline,
                request,
                response,
                arguments,
            ).body
        return result

    def prepare(
        self,
        *args: _MethodParamSpec.args,
        **kwargs: _MethodParamSpec.kwargs,
    ) -> PreparedResponse:
        arguments = self._argument_resolver.resolve(
            (self._client, *args),
            kwargs,
        )
        request = make_request(self._client, self._pipeline, arguments)
        with self._client.send_request(request) as response:
            processed = make_response_sync(
                self._client,
                self._pipeline,
                request,
                response,
                arguments,
                load_result=False,
            )
        return PreparedResponse(self._pipeline, request, processed, arguments)


class BoundAsyncMethod(Generic[_MethodParamSpec, _MethodResultT]):
    """Method of an async client.

    Await a call to get the result. `prepare()` returns decoded data and
    creates the result later, after the response is released.
    """

    __slots__ = ("_argument_resolver", "_client", "_pipeline")

    def __init__(
        self,
        pipeline: MethodPipeline[
            Concatenate[object, _MethodParamSpec],
            _MethodResultT,
        ],
        client: AsyncClient,
        argument_resolver: CallArgumentsResolver,
    ) -> None:
        self._pipeline = pipeline
        self._client = client
        self._argument_resolver = argument_resolver

    @property
    def result_type(self) -> object:
        """Declared type of the result."""
        return self._pipeline.result_type

    async def __call__(
        self,
        *args: _MethodParamSpec.args,
        **kwargs: _MethodParamSpec.kwargs,
    ) -> _MethodResultT:
        arguments = self._argument_resolver.resolve(
            (self._client, *args),
            kwargs,
        )
        request = make_request(self._client, self._pipeline, arguments)
        async with self._client.asend_request(request) as response:
            processed = await make_response_async(
                self._client,
                self._pipeline,
                request,
                response,
                arguments,
            )
        result: _MethodResultT = processed.body
        return result

    async def prepare(
        self,
        *args: _MethodParamSpec.args,
        **kwargs: _MethodParamSpec.kwargs,
    ) -> PreparedResponse:
        arguments = self._argument_resolver.resolve(
            (self._client, *args),
            kwargs,
        )
        request = make_request(self._client, self._pipeline, arguments)
        async with self._client.asend_request(request) as response:
            processed = await make_response_async(
                self._client,
                self._pipeline,
                request,
                response,
                arguments,
                load_result=False,
            )
        return PreparedResponse(self._pipeline, request, processed, arguments)
