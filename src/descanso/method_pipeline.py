from dataclasses import dataclass
from typing import ParamSpec, TypeVar

from .fields import FieldIn, FieldOut
from .method_spec import MethodSpec
from .request import RequestTransformer
from .response import ResponseTransformer
from .transformers.response import BodyModelLoad

_MethodResultT = TypeVar("_MethodResultT")
_MethodParamSpec = ParamSpec("_MethodParamSpec")


@dataclass
class MethodPipeline(MethodSpec[_MethodParamSpec, _MethodResultT]):
    """Steps of a method call.

    `result_loader` creates the result after `response_transformers`
    and before transformers of the client. Prepared responses postpone it.
    """

    fields_in: list[FieldIn]
    fields_out: list[FieldOut]
    request_transformers: list[RequestTransformer]
    response_transformers: list[ResponseTransformer]
    result_loader: BodyModelLoad | None = None
