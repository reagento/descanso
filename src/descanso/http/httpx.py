__all__ = [
    "AsyncHttpxClient",
    "HttpxClient",
    "HttpxResponseWrapper",
]

from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager, AbstractContextManager
from dataclasses import dataclass
from typing import IO

from httpx import AsyncClient as _AsyncClient
from httpx import Client as _Client
from httpx import Response

from descanso.client import (
    AsyncClient,
    AsyncResponseWrapper,
    SyncClient,
    SyncResponseWrapper,
)
from descanso.request import (
    FileData,
    HttpRequest,
    KeyValueList,
    RequestTransformer,
)
from descanso.response import ResponseTransformer
from .utils import CONTEXT_REUSE_ERROR, make_url_resolver

_FileName = str | None
_FileContent = IO[bytes] | bytes | str
_FileContentType = str | None
_HttpxFile = (
    _FileContent
    | tuple[_FileName, _FileContent]
    | tuple[_FileName, _FileContent, _FileContentType]
)


class HttpxResponseWrapper(SyncResponseWrapper, AsyncResponseWrapper):
    def __init__(self, response: Response) -> None:
        super().__init__(
            status_code=response.status_code,
            status_text=response.reason_phrase,
            url=str(response.url),
            raw_headers=response.headers,
        )
        self._raw_response = response

    def load_body(self) -> None:
        self.body = self._raw_response.content

    async def aload_body(self) -> None:
        self.body = self._raw_response.content


def to_httpx_files(files: KeyValueList[FileData]) -> KeyValueList[_HttpxFile]:
    httpx_files: KeyValueList[_HttpxFile] = []

    for key, file in files:
        if file.contents is None:
            continue

        file_payload = (
            file.filename,
            file.contents,
            file.content_type,
        )

        httpx_files.append((key, file_payload))

    return httpx_files


class HttpxClient(SyncClient):
    def __init__(
        self,
        base_url: str,
        session: _Client,
        transformers: Sequence[RequestTransformer | ResponseTransformer] = (),
    ) -> None:
        super().__init__(
            transformers=transformers,
        )

        self._resolve_url = make_url_resolver(base_url)
        self._session = session

    def send_request(
        self,
        request: HttpRequest,
    ) -> AbstractContextManager[SyncResponseWrapper]:
        return _HttpxContext(self._session, self._resolve_url, request)


@dataclass(slots=True, repr=False, eq=False)
class _HttpxContext:
    _session: _Client
    _resolve_url: Callable[[str], str]
    _request: HttpRequest | None

    def __enter__(self) -> HttpxResponseWrapper:
        request = self._request
        if request is None:
            raise RuntimeError(CONTEXT_REUSE_ERROR)
        self._request = None

        params = [pair for pair in request.query_params if pair[1] is not None]
        response = self._session.request(
            method=request.method,
            url=self._resolve_url(request.url),
            headers=request.headers.items(),
            data=request.body,
            params=params,
            files=to_httpx_files(request.files) if request.files else [],
        )

        return HttpxResponseWrapper(response)

    def __exit__(self, *exc: object) -> None:
        # HTTPX closes the response stream before request() returns.
        pass


class AsyncHttpxClient(AsyncClient):
    def __init__(
        self,
        base_url: str,
        session: _AsyncClient,
        transformers: Sequence[RequestTransformer | ResponseTransformer] = (),
    ) -> None:
        super().__init__(
            transformers=transformers,
        )

        self._resolve_url = make_url_resolver(base_url)
        self._session = session

    def asend_request(
        self,
        request: HttpRequest,
    ) -> AbstractAsyncContextManager[AsyncResponseWrapper]:
        return _AsyncHttpxContext(self._session, self._resolve_url, request)


@dataclass(slots=True, repr=False, eq=False)
class _AsyncHttpxContext:
    _session: _AsyncClient
    _resolve_url: Callable[[str], str]
    _request: HttpRequest | None

    async def __aenter__(self) -> HttpxResponseWrapper:
        request = self._request
        if request is None:
            raise RuntimeError(CONTEXT_REUSE_ERROR)
        self._request = None

        params = [pair for pair in request.query_params if pair[1] is not None]
        response = await self._session.request(
            method=request.method,
            url=self._resolve_url(request.url),
            headers=request.headers.items(),
            data=request.body,
            params=params,
            files=to_httpx_files(request.files) if request.files else [],
        )

        return HttpxResponseWrapper(response)

    async def __aexit__(self, *exc: object) -> None:
        # HTTPX closes the response stream before request() returns.
        pass
