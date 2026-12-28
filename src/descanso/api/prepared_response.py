from typing import TypeVar

from descanso.exceptions import MissingLoaderError
from descanso.method_pipeline import MethodPipeline
from descanso.request import HttpRequest
from descanso.response import HttpResponse

_T = TypeVar("_T")


class PreparedResponse:
    """Decoded response of a method call with postponed result creation.

    Transformers of the client have already processed the response and
    the connection is released. Create the result with `complete()` or
    create single models of decoded records with `complete_record()`.
    """

    __slots__ = ("_arguments", "_pipeline", "_request", "_response")

    def __init__(
        self,
        pipeline: MethodPipeline,
        request: HttpRequest,
        response: HttpResponse,
        arguments: dict[str, object],
    ) -> None:
        self._pipeline = pipeline
        self._request = request
        self._response = response
        self._arguments = arguments

    @property
    def data(self) -> object:
        """Decoded body of the response."""
        return self._response.body

    @property
    def result_type(self) -> object:
        """Type of the result chosen for the call.

        It takes `EXTRA_RESPONSE_TYPE` of the request into account.
        """
        loader = self._pipeline.result_loader
        if loader is None:
            return self._pipeline.result_type
        return loader.result_type(self._pipeline, self._request)

    def complete(self) -> object:
        """Create the result as the method does it, call it once."""
        loader = self._pipeline.result_loader
        if loader is None:
            return self._response.body
        return loader.transform_response(
            self._pipeline,
            self._pipeline.fields_in,
            self._pipeline.fields_out,
            self._arguments,
            self._request,
            self._response,
        ).body

    def can_complete_record(self, model: type) -> bool:
        """Check if `complete_record()` can create models of the class."""
        loader = self._pipeline.result_loader
        return loader is not None and loader.loader is not None

    def complete_record(self, data: object, model: type[_T]) -> _T:
        """Create a model of the record with the loader of the method."""
        loader = self._pipeline.result_loader
        if loader is None:
            raise MissingLoaderError(model)
        return loader.load_record(data, model)
