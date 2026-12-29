from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .request import HttpRequest


class HttpStatusError(RuntimeError):
    """Response status is not allowed.

    `request` is the request of the rejected response if the error is
    raised by the status check of a method, such as `ErrorRaiser`.
    `repeatable` is set by the HTTP attempt sending that request: it was
    a GET request without a body and files when it was sent.
    """

    def __init__(
        self,
        status_code: int,
        status_text: str,
        body: Any,
        *,
        request: "HttpRequest | None" = None,
        repeatable: bool = False,
    ):
        self.status_code = status_code
        self.status_text = status_text
        self.body = body
        self.request = request
        self.repeatable = repeatable

    def __repr__(self):
        return (
            f"{self.__class__.__name__}"
            f"({self.status_code}, {self.status_text!r}, {self.body!r})"
        )

    __str__ = __repr__


class ClientError(HttpStatusError):
    pass


class ServerError(HttpStatusError):
    pass


class MissingLoaderError(TypeError):
    """Method has no response body loader to create the model."""

    def __init__(self, model: type) -> None:
        self.model = model

    def __str__(self) -> str:
        return f"No response body loader to create {self.model!r}"


class IncompatibleMiddlewareError(TypeError):
    """Middleware cannot be used where it is set.

    Sync clients and transformers need sync middleware, async clients need
    async one. `owner` is the method or the transformer.
    """

    def __init__(self, owner: str, middleware: object) -> None:
        self.owner = owner
        self.middleware = middleware

    def __str__(self) -> str:
        return f"{self.middleware!r} cannot be used by {self.owner}"
