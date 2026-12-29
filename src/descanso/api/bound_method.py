from typing import Concatenate, Generic, ParamSpec, TypeVar

from descanso.client import AsyncClient, BaseClient, SyncClient
from descanso.method_pipeline import MethodPipeline
from descanso.request import HttpRequest
from .attempt import afetch, fetch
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
        _, response = fetch(
            self._pipeline, self._client, request, arguments, prepare=False,
        )
        result: _MethodResultT = response.body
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
        sent, response = fetch(
            self._pipeline, self._client, request, arguments, prepare=True,
        )
        return PreparedResponse(self._pipeline, sent, response, arguments)


class BoundAsyncMethod(Generic[_MethodParamSpec, _MethodResultT]):
    """Method of an async client.

    Await a call to get the result. `prepare_async()` returns decoded data
    and creates the result later, after the response is released.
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
        _, response = await afetch(
            self._pipeline, self._client, request, arguments, prepare=False,
        )
        result: _MethodResultT = response.body
        return result

    async def prepare_async(
        self,
        *args: _MethodParamSpec.args,
        **kwargs: _MethodParamSpec.kwargs,
    ) -> PreparedResponse:
        arguments = self._argument_resolver.resolve(
            (self._client, *args),
            kwargs,
        )
        request = make_request(self._client, self._pipeline, arguments)
        sent, response = await afetch(
            self._pipeline, self._client, request, arguments, prepare=True,
        )
        return PreparedResponse(self._pipeline, sent, response, arguments)
