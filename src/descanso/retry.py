"""Repeating HTTP attempts answered with 503 Service Unavailable.

Pass `RetryUnavailable` to `exchange_middleware` of a builder used by sync
clients, `AsyncRetryUnavailable` for async clients.
"""

import asyncio
import time
from collections.abc import Awaitable, Callable
from copy import deepcopy
from dataclasses import dataclass, replace
from http import HTTPStatus
from typing import TypeVar

from kiss_headers import Header, Headers

from .exceptions import HttpStatusError
from .middleware import AsyncHandler, Handler
from .request import HttpRequest, is_repeatable

OutputT = TypeVar("OutputT")


class NonPositiveAttemptsError(ValueError):
    def __init__(self, max_attempts: int) -> None:
        self.max_attempts = max_attempts

    def __str__(self) -> str:
        return f"max_attempts must be at least 1, got {self.max_attempts}"


class NegativeDelayError(ValueError):
    def __init__(self, delay: float) -> None:
        self.delay = delay

    def __str__(self) -> str:
        return f"delay must not be negative, got {self.delay}"


@dataclass(frozen=True, slots=True)
class RetryUnavailable:
    """Middleware repeating a GET request answered with HTTP 503.

    `max_attempts` includes the first attempt. `delay` is the pause in
    seconds before every next attempt, `sleep` waits for it. Only the
    rejection of the sent request by the status check of the method is
    repeated: errors of other transformers, of nested calls and requests
    replaced by inner middleware are not. The error of the last attempt is
    raised.
    """

    max_attempts: int = 2
    delay: float = 0
    sleep: Callable[[float], object] = time.sleep

    def __post_init__(self) -> None:
        check_settings(self.max_attempts, self.delay)

    def __call__(
        self,
        request: HttpRequest,
        call_next: Handler[HttpRequest, OutputT],
    ) -> OutputT:
        if not is_repeatable(request):
            return call_next(request)
        for _ in range(self.max_attempts - 1):
            attempt = copy_request(request)
            try:
                return call_next(attempt)
            except HttpStatusError as error:
                if not is_unavailable(error, attempt):
                    raise
            if self.delay:
                self.sleep(self.delay)
        return call_next(copy_request(request))


@dataclass(frozen=True, slots=True)
class AsyncRetryUnavailable:
    """Async version of `RetryUnavailable`, `sleep` is awaited."""

    max_attempts: int = 2
    delay: float = 0
    sleep: Callable[[float], Awaitable[object]] = asyncio.sleep

    def __post_init__(self) -> None:
        check_settings(self.max_attempts, self.delay)

    async def __call__(
        self,
        request: HttpRequest,
        call_next: AsyncHandler[HttpRequest, OutputT],
    ) -> OutputT:
        if not is_repeatable(request):
            return await call_next(request)
        for _ in range(self.max_attempts - 1):
            attempt = copy_request(request)
            try:
                return await call_next(attempt)
            except HttpStatusError as error:
                if not is_unavailable(error, attempt):
                    raise
            if self.delay:
                await self.sleep(self.delay)
        return await call_next(copy_request(request))


def check_settings(max_attempts: int, delay: float) -> None:
    if max_attempts < 1:
        raise NonPositiveAttemptsError(max_attempts)
    if delay < 0:
        raise NegativeDelayError(delay)


def is_unavailable(error: HttpStatusError, attempt: HttpRequest) -> bool:
    """Check if the status check rejected the attempt with HTTP 503.

    The request of the error must be the sent attempt, repeatable when it
    was checked.
    """
    return (
        error.request is attempt
        and error.repeatable
        and error.status_code == HTTPStatus.SERVICE_UNAVAILABLE
    )


def copy_request(request: HttpRequest) -> HttpRequest:
    """Return a request which changes do not affect the original one.

    Contents of files are not copied, repeated requests have no files.
    """
    return replace(
        request,
        files=list(request.files),
        query_params=deepcopy(request.query_params),
        headers=Headers(
            *(Header(item.name, item.content) for item in request.headers),
        ),
        extras=deepcopy(request.extras),
    )
