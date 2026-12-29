.. _middleware:

Middleware
************************************

Middleware wraps a step of a method call. It gets the input of the step
and ``call_next``, the wrapped step. It may change the input, return its own
result, handle errors or call the step again.

.. code-block:: python

    def log_requests(request, call_next):
        print("send", request.method, request.url)
        response = call_next(request)
        print("got", response.status_code)
        return response

Functions and objects with ``__call__`` can be used alike.


HTTP attempt
====================================

``exchange_middleware`` of a builder wraps every HTTP attempt: sending the
request, checking the status and processing the response. Middleware gets
the ready ``HttpRequest`` and returns the processed ``HttpResponse``. The
connection is released when ``call_next`` returns.

.. code-block:: python

    from descanso import RestBuilder
    from descanso.retry import RetryUnavailable

    rest = RestBuilder(
        response_body_loader=Retort(),
        exchange_middleware=[RetryUnavailable(max_attempts=3), log_requests],
    )

The first middleware is the outermost one: here ``log_requests`` runs for
every attempt. A method can have its own list, it replaces the list of the
builder: ``@rest.get("users", exchange_middleware=[...])``.

The same parameter works for ``JsonRPCBuilder``:

.. code-block:: python

    from descanso import JsonRPCBuilder

    jsonrpc = JsonRPCBuilder(
        url="/rpc",
        exchange_middleware=[RetryUnavailable()],
    )

Async clients need async middleware, where ``call_next`` is awaited:

.. code-block:: python

    async def log_requests(request, call_next):
        response = await call_next(request)
        print("got", response.status_code)
        return response

Middleware is async if it is ``async def`` or is annotated as returning
an awaitable. A sync client raises ``IncompatibleMiddlewareError`` for async
middleware before sending anything, and vice versa.


Retries
====================================

``RetryUnavailable`` (``AsyncRetryUnavailable`` for async clients) repeats
a request answered with HTTP 503 Service Unavailable. ``max_attempts``
includes the first attempt, it is 2 by default. ``delay`` is a pause in
seconds before every next attempt, there is no pause by default.

.. code-block:: python

    from descanso.retry import AsyncRetryUnavailable, RetryUnavailable

    # up to 3 attempts with a pause of 0.5 s between them
    retry = RetryUnavailable(max_attempts=3, delay=0.5)
    async_retry = AsyncRetryUnavailable(max_attempts=3, delay=0.5)

* Only ``GET`` requests without a body and files are repeated.
* Only the status check of the method, such as the default ``ErrorRaiser``,
  rejecting the sent request causes a retry. If the check allows 503,
  nothing is repeated. Errors of response decoding, JSON-RPC errors, errors
  of other transformers and of nested calls are not repeated.
* If inner middleware replaces the request with another object, the
  attempt is not repeated. Change the request in place to keep retries.
* Every attempt sends a copy of the request, changes of one attempt do not
  affect the next one.
* The pause starts after the response of the failed attempt is released,
  there is no pause after the last attempt.
* If all attempts fail, the error of the last attempt is raised.
* ``sleep`` waits for the pause: ``time.sleep`` by default,
  ``asyncio.sleep`` in ``AsyncRetryUnavailable``. Pass another function,
  for example, to wait in tests without real pauses.

Put ``RetryUnavailable`` before middleware which must run for every attempt.


Single transformer
====================================

Wrap a transformer with ``AroundResponse`` or ``AroundRequest`` and use it
instead of the transformer. Such middleware is always sync, it gets the
response or the request. Async middleware is rejected with
``IncompatibleMiddlewareError`` when the wrapper is created.

.. code-block:: python

    import time

    from descanso.middleware import AroundResponse
    from descanso.transformers.response import JsonLoad

    def measure(response, call_next):
        start = time.perf_counter()
        result = call_next(response)
        print("decoded in", time.perf_counter() - start)
        return result

    rest = RestBuilder(
        response_body_pre_load=AroundResponse(JsonLoad(), measure),
    )

The wrapped transformer keeps its fields and still asks for the response
body when it needs it.


Related models
====================================

A call through an ORM session (:ref:`orm`) prepares the response with the
HTTP attempt of the method, including its middleware, and then creates the
result. Only the root request is repeated by the root method, related
models are requested by their own loader methods with their own middleware.
A failure while loading related models does not repeat the root request.
