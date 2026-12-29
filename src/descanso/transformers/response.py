import json
from collections.abc import Sequence
from typing import Any, TypeVar

from descanso.client import Loader
from descanso.exceptions import ClientError, MissingLoaderError, ServerError
from descanso.fields import EXTRA_RESPONSE_TYPE, FieldIn, FieldOut
from descanso.method_spec import MethodSpec
from descanso.request import HttpRequest, get_last_extra
from descanso.response import BaseResponseTransformer, HttpResponse

_T = TypeVar("_T")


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
        type_hint = self._requested_type(request)
        if type_hint is ...:
            type_hint = spec.result_type
            if type_hint is HttpResponse:
                return response.as_body()
            if type_hint is Any or type_hint is object:
                return response

        if loader is not None:
            response.body = loader.load(response.body, type_hint)
        return response

    def result_type(self, spec: MethodSpec, request: HttpRequest) -> object:
        """Return the type of the result chosen for the request.

        `EXTRA_RESPONSE_TYPE` is taken into account even without a loader.
        """
        override = get_last_extra(request, EXTRA_RESPONSE_TYPE, ...)
        type_hint = self.type_hint if override is ... else override
        return spec.result_type if type_hint is ... else type_hint

    def load_record(self, data: object, model: type[_T]) -> _T:
        """Create a single model from decoded data."""
        if self.loader is None:
            raise MissingLoaderError(model)
        record: _T = self.loader.load(data, model)
        return record

    def _requested_type(self, request: HttpRequest) -> object:
        """Return the type set for the request or `...` if not set."""
        override = (
            get_last_extra(request, EXTRA_RESPONSE_TYPE, ...)
            if self.loader is not None
            else ...
        )
        return self.type_hint if override is ... else override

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
                    request=request,
                )

            raise ClientError(
                status_code=response.status_code,
                status_text=response.status_text,
                body=response.body,
                request=request,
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
        return response.as_body()

    def __repr__(self):
        return f"{self.__class__.__name__}(need_body={self._need_body})"
