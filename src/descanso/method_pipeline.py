from collections.abc import Sequence
from dataclasses import dataclass
from typing import ParamSpec, TypeVar

from .fields import FieldIn, FieldOut
from .method_spec import MethodSpec
from .middleware import AsyncMiddleware, Middleware
from .request import HttpRequest, RequestTransformer
from .response import HttpResponse, ResponseTransformer
from .transformers.response import BodyModelLoad

ExchangeMiddleware = (
    Middleware[HttpRequest, HttpResponse]
    | AsyncMiddleware[HttpRequest, HttpResponse]
)

_MethodResultT = TypeVar("_MethodResultT")
_MethodParamSpec = ParamSpec("_MethodParamSpec")


@dataclass
class MethodPipeline(MethodSpec[_MethodParamSpec, _MethodResultT]):
    """Steps of a method call.

    `result_loader` creates the result after `response_transformers`
    and before transformers of the client. Prepared responses postpone it.
    `exchange_middleware` wraps every HTTP attempt, the first one is
    the outermost.
    """

    fields_in: list[FieldIn]
    fields_out: list[FieldOut]
    request_transformers: list[RequestTransformer]
    response_transformers: list[ResponseTransformer]
    result_loader: BodyModelLoad | None = None
    exchange_middleware: Sequence[ExchangeMiddleware] = ()
