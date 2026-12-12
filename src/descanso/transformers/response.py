import json
from collections.abc import Sequence
from typing import Any

from descanso.client import Loader
from descanso.exceptions import ClientError, ServerError
from descanso.fields import EXTRA_RESPONSE_TYPE, FieldIn, FieldOut
from descanso.method_spec import MethodSpec
from descanso.request import HttpRequest, get_last_extra
from descanso.response import BaseResponseTransformer, HttpResponse


def _keep_response(response: HttpResponse) -> HttpResponse:
    return HttpResponse(
        url=response.url,
        status_code=response.status_code,
        status_text=response.status_text,
        headers=response.headers,
        body=response,
    )


class BodyModelLoad(BaseResponseTransformer):
    """Omit the type hint to use the method's return annotation.

    Use Extra with EXTRA_RESPONSE_TYPE to select the response type per call.
    """

    def __init__(
        self,
        type_hint: object = ...,
        loader: Loader | None = None,
    ) -> None:
        self.type_hint = type_hint
        self.loader = loader

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, Any],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        loader = self.loader
        override = (
            get_last_extra(request, EXTRA_RESPONSE_TYPE, ...)
            if loader is not None
            else ...
        )
        type_hint = self.type_hint if override is ... else override
        if type_hint is ...:
            type_hint = spec.result_type
            if type_hint is HttpResponse:
                return _keep_response(response)
            if type_hint is Any or type_hint is object:
                return response

        if loader is not None:
            response.body = loader.load(response.body, type_hint)
        return response

    def __repr__(self):
        return (
            f"{self.__class__.__name__}({self.type_hint!r}, {self.loader!r})"
        )


class JsonLoad(BaseResponseTransformer):
    def __init__(self, codes: Sequence[int] = (200, 201, 202)):
        self.codes = codes

    def need_response_body(self, response: HttpResponse) -> bool:
        return response.status_code in self.codes

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, Any],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        if response.status_code not in self.codes:
            return response

        response.body = json.loads(response.body)
        return response

    def __repr__(self):
        return f"{self.__class__.__name__}()"


class ErrorRaiser(BaseResponseTransformer):
    def __init__(
        self,
        *,
        codes: Sequence[int] | None = None,
        except_codes: Sequence[int] | None = None,
        need_body: bool = False,
    ) -> None:
        self._need_body = need_body
        self.codes = codes
        self.except_codes = except_codes

    def need_response_body(self, response: HttpResponse) -> bool:
        return self._need_body

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, Any],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        if not self._is_status_code_allowed(response.status_code):
            if response.status_code >= 500:  # noqa: PLR2004
                raise ServerError(
                    status_code=response.status_code,
                    status_text=response.status_text,
                    body=response.body,
                )

            raise ClientError(
                status_code=response.status_code,
                status_text=response.status_text,
                body=response.body,
            )
        return response

    def _is_status_code_allowed(self, code: int) -> bool:
        if self.except_codes and code not in self.except_codes:
            return False

        if self.codes and code in self.codes:
            return False

        if not self.codes and not self.except_codes and code >= 400:  # noqa: PLR2004
            return False

        return True

    def __repr__(self):
        return f"{self.__class__.__name__}({self.codes!r}, {self._need_body})"


class KeepResponse(BaseResponseTransformer):
    def __init__(self, *, need_body: bool):
        self._need_body = need_body

    def need_body(self, response: HttpResponse) -> bool:
        return self._need_body

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, Any],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        return _keep_response(response)

    def __repr__(self):
        return f"{self.__class__.__name__}(need_body={self._need_body})"
