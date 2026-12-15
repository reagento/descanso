from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager

from aiohttp import ClientResponse, ClientSession, FormData

from descanso.client import (
    AsyncClient,
    AsyncResponseWrapper,
)
from descanso.request import HttpRequest, RequestTransformer
from descanso.response import ResponseTransformer
from .utils import make_url_resolver


class AiohttpResponseWrapper(AsyncResponseWrapper):
    def __init__(self, response: ClientResponse) -> None:
        super().__init__(
            status_code=response.status,
            status_text=response.reason,
            raw_headers=response.headers,
        )
        self._raw_response = response

    async def aload_body(self) -> None:
        self.body = await self._raw_response.read()


class AiohttpClient(AsyncClient):
    def __init__(
        self,
        base_url: str,
        session: ClientSession,
        transformers: Sequence[RequestTransformer | ResponseTransformer] = (),
    ) -> None:
        super().__init__(
            transformers=transformers,
        )
        self._resolve_url = make_url_resolver(base_url)
        self._session = session

    @asynccontextmanager
    async def asend_request(
        self,
        request: HttpRequest,
    ) -> AsyncIterator[AsyncResponseWrapper]:
        data = request.body
        if request.files:
            data = FormData(data or {})
            for name, file in request.files:
                data.add_field(
                    name,
                    filename=file.filename,
                    content_type=file.content_type,
                    value=file.contents,
                )

        async with self._session.request(
            method=request.method,
            url=self._resolve_url(request.url),
            headers=request.headers,
            data=data,
            params=[(k, v) for k, v in request.query_params if v is not None],
        ) as resp:
            yield AiohttpResponseWrapper(resp)
