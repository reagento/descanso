from typing import TypeVar

import httpx
from requests import Response, Session

from .api import CONTENT_TYPE_HEADER, JSON_CONTENT_TYPE

_T = TypeVar("_T")


class StubFactory:
    def load(self, data: _T, class_: type[_T]) -> _T:
        return data

    def dump(
        self,
        data: object,
        class_: type[object] | None = None,
    ) -> object:
        if isinstance(data, dict) and class_ is not None:
            return {name: data[name] for name in class_.__annotations__}
        return data


class FakeResponse(Response):
    def __init__(self, body: bytes) -> None:
        super().__init__()
        self.status_code = 200
        self.reason = "OK"
        self.encoding = "utf-8"
        self.headers[CONTENT_TYPE_HEADER] = JSON_CONTENT_TYPE
        self._content = body


class FakeSession(Session):
    def set_response(self, body: bytes) -> None:
        self._response = FakeResponse(body)

    def request(self, method: str, url: str, **kwargs: object) -> Response:
        return self._response


class FakeHttpxClient(httpx.Client):
    def set_response(self, body: bytes) -> None:
        self._response = httpx.Response(
            200,
            headers={CONTENT_TYPE_HEADER: JSON_CONTENT_TYPE},
            content=body,
        )

    def request(
        self,
        method: str,
        url: str | httpx.URL,
        **kwargs: object,
    ) -> httpx.Response:
        return self._response
