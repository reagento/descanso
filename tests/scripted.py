"""Clients answering with scripted responses and recording their use."""

import asyncio
import json
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from copy import deepcopy
from dataclasses import dataclass, field

from descanso.client import (
    AsyncClient,
    AsyncResponseWrapper,
    SyncClient,
    SyncResponseWrapper,
)
from descanso.request import HttpRequest, RequestTransformer
from descanso.response import ResponseTransformer


@dataclass(frozen=True)
class SentRequest:
    method: str
    url: str
    query_params: list[tuple[str, object]]
    headers: list[tuple[str, str]]
    extras: list[tuple[str, object]]


@dataclass
class Server:
    """Answers with replies in order, the last one is repeated.

    Like a pool of one connection, a response must be released before
    the next request is sent. Bytes are sent as is, other bodies as JSON.
    Async reading of the body of the request number `stall_on` sets
    `stalled` and never ends.
    """

    replies: list[tuple[int, object]]
    stall_on: int = 0
    stalled: asyncio.Event = field(default_factory=asyncio.Event)
    requests: list[SentRequest] = field(default_factory=list)
    body_reads: int = 0
    open_responses: int = 0

    def reply(self, request: HttpRequest) -> "ScriptedResponse":
        if self.open_responses:
            message = "The connection is busy"
            raise AssertionError(message)
        self.requests.append(SentRequest(
            request.method,
            request.url,
            deepcopy(request.query_params),
            [
                (str(name), str(value))
                for name, value in request.headers.items()
            ],
            deepcopy(request.extras),
        ))
        index = min(len(self.requests), len(self.replies)) - 1
        status, body = self.replies[index]
        if not isinstance(body, bytes):
            body = json.dumps(body).encode()
        stalls = len(self.requests) == self.stall_on
        return ScriptedResponse(self, status, body, stalls=stalls)


class ScriptedResponse(SyncResponseWrapper, AsyncResponseWrapper):
    def __init__(
        self,
        server: Server,
        status: int,
        content: bytes,
        *,
        stalls: bool,
    ) -> None:
        super().__init__(status_code=status, status_text=str(status))
        self._server = server
        self._content = content
        self._stalls = stalls

    def load_body(self) -> None:
        self._server.body_reads += 1
        self.body = self._content

    async def aload_body(self) -> None:
        if self._stalls:
            self._server.stalled.set()
            await asyncio.Event().wait()
        self.load_body()


class ScriptedClient(SyncClient):
    def __init__(
        self,
        server: Server,
        transformers: Sequence[RequestTransformer | ResponseTransformer] = (),
    ) -> None:
        super().__init__(transformers)
        self.server = server

    @contextmanager
    def send_request(self, request: HttpRequest) -> Iterator[ScriptedResponse]:
        response = self.server.reply(request)
        self.server.open_responses += 1
        try:
            yield response
        finally:
            self.server.open_responses -= 1


class AsyncScriptedClient(AsyncClient):
    def __init__(self, server: Server) -> None:
        super().__init__([])
        self.server = server

    @asynccontextmanager
    async def asend_request(
        self,
        request: HttpRequest,
    ) -> AsyncIterator[ScriptedResponse]:
        response = self.server.reply(request)
        self.server.open_responses += 1
        try:
            yield response
        finally:
            self.server.open_responses -= 1
