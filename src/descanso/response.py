from abc import abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from kiss_headers import Headers, parse_it

from .fields import FieldIn, FieldOut, Transformer
from .method_spec import MethodSpec
from .request import HttpRequest


@dataclass
class HttpResponse:
    status_code: int
    status_text: str
    url: str = ""
    body: Any = None
    raw_headers: Mapping[str, str] | None = field(
        default=None,
        kw_only=True,
        repr=False,
    )
    _headers: Headers | None = field(
        default=None,
        init=False,
        repr=False,
        compare=False,
    )

    @property
    def headers(self) -> Headers:
        if self._headers is None:
            if self.raw_headers is None:
                self._headers = Headers()
            else:
                self._headers = parse_it(self.raw_headers)
        return self._headers

    @headers.setter
    def headers(self, headers: Headers) -> None:
        self._headers = headers

    def as_body(self) -> "HttpResponse":
        """Let subsequent transformers work with the full response as body."""
        wrapper = HttpResponse(
            status_code=self.status_code,
            status_text=self.status_text,
            url=self.url,
            body=self,
            raw_headers=self.raw_headers,
        )
        wrapper._headers = self._headers
        return wrapper

    def get_raw_header(
        self,
        name: str,
        default: str | None = None,
    ) -> str | None:
        """Read the transport value, ignoring edits to parsed headers."""
        if self.raw_headers is None:
            return default
        return self.raw_headers.get(name, default)


@runtime_checkable
class ResponseTransformer(Transformer, Protocol):
    @abstractmethod
    def need_response_body(self, response: HttpResponse) -> bool:
        raise NotImplementedError

    @abstractmethod
    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, Any],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        raise NotImplementedError


class BaseResponseTransformer(ResponseTransformer):
    def need_response_body(self, response: HttpResponse) -> bool:
        return False

    def transform_fields(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
    ) -> Sequence[FieldOut]:
        return []

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, Any],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        return response

    def __or__(self, other: ResponseTransformer) -> "PipeResponseTransformer":
        return PipeResponseTransformer(self, other)

    def __ror__(self, other: ResponseTransformer) -> "PipeResponseTransformer":
        return PipeResponseTransformer(other, self)


class PipeResponseTransformer(BaseResponseTransformer):
    def __init__(self, *others: ResponseTransformer) -> None:
        self.others = others

    def need_response_body(self, response: HttpResponse) -> bool:
        return any(other.need_response_body(response) for other in self.others)

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, Any],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        for other in self.others:
            response = other.transform_response(
                spec,
                fields_in,
                fields_out,
                data,
                request,
                response,
            )
        return response
