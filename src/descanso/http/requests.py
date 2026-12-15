from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass

from requests import Response, Session

from descanso.client import (
    SyncClient,
    SyncResponseWrapper,
)
from descanso.request import HttpRequest, RequestTransformer
from descanso.response import ResponseTransformer
from .utils import CONTEXT_REUSE_ERROR, make_url_resolver


class RequestsResponseWrapper(SyncResponseWrapper):
    def __init__(self, response: Response) -> None:
        super().__init__(
            status_code=response.status_code,
            status_text=response.reason,
            raw_headers=response.headers,
        )
        self._raw_response = response

    def load_body(self) -> None:
        self.body = self._raw_response.content


class RequestsClient(SyncClient):
    def __init__(
        self,
        base_url: str,
        session: Session,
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
        return _RequestsContext(self._session, self._resolve_url, request)


@dataclass(slots=True, repr=False, eq=False)
class _RequestsContext:
    _session: Session
    _resolve_url: Callable[[str], str]
    _request: HttpRequest | None

    def __enter__(self) -> RequestsResponseWrapper:
        request = self._request
        if request is None:
            raise RuntimeError(CONTEXT_REUSE_ERROR)
        self._request = None

        params = [pair for pair in request.query_params if pair[1] is not None]
        resp = self._session.request(
            method=request.method,
            url=self._resolve_url(request.url),
            headers=request.headers,
            data=request.body,
            params=params,
            files=[
                (name, (data.filename, data.contents, data.content_type))
                for name, data in request.files
            ],
        )
        return RequestsResponseWrapper(resp)

    def __exit__(self, *exc: object) -> None:
        # By default, Requests reads the body and releases the connection.
        pass
