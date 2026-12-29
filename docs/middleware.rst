.. _middleware:

Middleware
************************************

Middleware is a function that runs around a step of a method call, for
example around sending a request. It gets the input of the step and
``call_next``, the step itself. Middleware decides what to do: change the
input, call the step, look at the result, handle errors or call the step
again.

.. code-block:: python

    def log_requests(request, call_next):
        print("send", request.method, request.url)
        response = call_next(request)  # do the step
        print("got", response.status_code)
        return response

A function or an object with ``__call__`` can be middleware.


HTTP requests
====================================

Pass middleware to ``exchange_middleware`` of a builder. It runs around
every HTTP request of its methods: sending the request, checking the
status and reading the response. It gets the ready ``HttpRequest`` and
returns the ``HttpResponse``. The connection is closed when ``call_next``
returns.

.. code-block:: python

    from descanso import RestBuilder

    rest = RestBuilder(
        response_body_loader=Retort(),
        exchange_middleware=[log_requests],
    )

``JsonRPCBuilder`` has the same parameter:

.. code-block:: python

    from descanso import JsonRPCBuilder

    jsonrpc = JsonRPCBuilder(url="/rpc", exchange_middleware=[log_requests])

Async clients need async middleware, ``call_next`` is awaited there:

.. code-block:: python

    async def log_requests(request, call_next):
        response = await call_next(request)
        print("got", response.status_code)
        return response

Middleware is async if it is ``async def`` or is annotated as returning
an awaitable. A sync client raises ``IncompatibleMiddlewareError`` for
async middleware before sending anything, and an async client does the
same for sync middleware.


Several middleware
====================================

Put several middleware into the list. They run in the order of the list
and finish in the reverse order, like nested ``with`` blocks:

.. code-block:: python

    def first(request, call_next):
        print("first: before")
        response = call_next(request)  # runs `second` and the request
        print("first: after")
        return response

    def second(request, call_next):
        print("second: before")
        response = call_next(request)  # sends the request
        print("second: after")
        return response

    rest = RestBuilder(exchange_middleware=[first, second])

    # a call prints:
    # first: before
    # second: before
    # second: after
    # first: after


Choosing methods
====================================

Middleware runs every time a method that has it is called. You choose
which methods have it:

* put it into the builder to use it in all methods of the builder;
* make a new builder with ``with_params()`` to use it in a group of methods;
* put it into the decorator to use it in one method.

.. code-block:: python

    from descanso.retry import RetryUnavailable

    # all methods made by this builder log requests
    rest = RestBuilder(
        response_body_loader=Retort(),
        exchange_middleware=[log_requests],
    )

    # methods made by this builder also retry,
    # other settings are copied from `rest`
    retrying = rest.with_params(
        exchange_middleware=[RetryUnavailable(3, delay=0.5), log_requests],
    )


    class Client(RequestsClient):
        @rest.get("users/{id}")  # logs
        def get_user(self, id: int) -> User: ...

        @retrying.get("reports")  # retries and logs
        def get_reports(self) -> list[Report]: ...

        # only this method has no middleware
        @rest.post("users", exchange_middleware=[])
        def create_user(self, body: User) -> User: ...

Things to keep in mind:

* A new list does not add to the old one, it replaces it. That is why
  ``retrying`` has ``log_requests`` in its list again.
* The order matters here too. In ``retrying`` the retry goes first, so
  ``log_requests`` runs on every attempt. Put ``log_requests`` first to
  run it once per call.
* If you declare the same methods for sync and async clients, make two
  builders: one with sync middleware, another with async one, for example
  ``RetryUnavailable`` and ``AsyncRetryUnavailable``.


Conditions and settings
====================================

To skip some requests, check the request in the middleware and just call
``call_next`` if it is not the one you need. You can check the response or
the error the same way. To give the middleware settings, make it a class
and pass them to the constructor. Different methods can use different
instances.

.. code-block:: python

    import time


    class LogSlow:
        """Logs requests to `path` that take longer than `limit` seconds."""

        def __init__(self, path, limit):
            self.path = path
            self.limit = limit

        def __call__(self, request, call_next):
            if not request.url.startswith(self.path):
                return call_next(request)  # not our request, do nothing
            start = time.perf_counter()
            response = call_next(request)
            if time.perf_counter() - start > self.limit:
                print("slow", request.url, response.status_code)
            return response


    rest = RestBuilder(exchange_middleware=[LogSlow("reports", limit=1.0)])


Arguments of the method
====================================

Middleware gets only the request, not the arguments of the method. To give
it an argument, put the argument into the request with ``Extra``. Extras
are not sent to the server. Read them with ``get_last_extra()``:

.. code-block:: python

    from descanso.request import get_last_extra
    from descanso.transformers.request import Extra

    def log_trace(request, call_next):
        trace_id = get_last_extra(request, "trace_id", None)
        print("trace", trace_id)
        return call_next(request)

    rest = RestBuilder(exchange_middleware=[log_trace])

    class Client(RequestsClient):
        # `trace_id` goes to the extras, not to the query
        @rest.get("reports", Extra("trace_id", "{trace_id}"))
        def get_reports(self, trace_id: str) -> list[Report]: ...

    client.get_reports(trace_id="abc")  # prints: trace abc

Arguments sent to the server are in the request too: ``request.headers``
and ``request.query_params``.


Retries
====================================

``RetryUnavailable`` sends the request again if the server answers
503 Service Unavailable. Use ``AsyncRetryUnavailable`` for async clients.

* ``max_attempts`` is how many times the request can be sent in total,
  the first time included. It is 2 by default.
* ``delay`` is how many seconds to wait before sending again. It is 0 by
  default, so there is no wait.

.. code-block:: python

    from descanso.retry import AsyncRetryUnavailable, RetryUnavailable

    # send up to 3 times, wait 0.5 s before each new attempt
    retry = RetryUnavailable(max_attempts=3, delay=0.5)
    async_retry = AsyncRetryUnavailable(max_attempts=3, delay=0.5)

What is retried:

* Only ``GET`` requests without a body and files. Other requests are sent
  once.
* Only when the status check of the method, such as the default
  ``ErrorRaiser``, rejects the 503 answer. If the check accepts 503, there
  is no retry.
* Other errors are not retried: a broken response body, JSON-RPC errors,
  errors raised by other transformers or by other calls made inside them.
* If middleware placed after the retry replaces the request with a new
  object, there is no retry. Change the request itself instead.

How it works:

* Each attempt sends its own copy of the request. Changes made during one
  attempt do not get into the next one.
* The wait starts after the previous response is closed. There is no wait
  after the last attempt.
* If all attempts fail, you get the error of the last one.
* The wait is done by ``sleep``: ``time.sleep`` by default,
  ``asyncio.sleep`` for ``AsyncRetryUnavailable``. You can pass another
  function, for example, to avoid real waiting in tests.


.. _middleware-steps:

Other steps
====================================

Besides the whole HTTP request, you can wrap a single step of a call.
Wrap the step and pass it to the same place where you would pass the step
itself. The wrapped step is used instead of the original one.

Transformers
------------------------------------

Wrap a transformer with ``AroundResponse`` or ``AroundRequest``. Their
middleware gets the response or the request and is always sync, async
middleware raises ``IncompatibleMiddlewareError``. The wrapped transformer
works as before: it keeps its parameters and still reads the response body
when it needs it.

.. code-block:: python

    import time

    from descanso.middleware import AroundResponse
    from descanso.transformers.response import JsonLoad

    def measure(response, call_next):
        start = time.perf_counter()
        result = call_next(response)
        print("read in", time.perf_counter() - start)
        return result

    rest = RestBuilder(
        response_body_pre_load=AroundResponse(JsonLoad(), measure),
    )

Where to pass a wrapped step:

==============================  ===============================================================
Step                            How to wrap
==============================  ===============================================================
your transformer of a method    ``@rest.get("users", AroundRequest(Header(...), middleware))``
writing the request body        ``request_body_post_dump=AroundRequest(JsonDump(), middleware)``
writing query parameters        ``query_param_post_dump=AroundRequest(FormQuery(), middleware)``
checking the status             ``error_raiser=AroundResponse(ErrorRaiser(), middleware)``
reading the response body       ``response_body_pre_load=AroundResponse(JsonLoad(), middleware)``
checking JSON-RPC errors        ``json_rpc_error_raiser=AroundResponse(JsonRPCErrorRaiser(), middleware)``
transformer of a client         ``Client(..., transformers=[AroundResponse(..., middleware)])``
==============================  ===============================================================

These settings work like ``exchange_middleware``: set them in the builder,
in ``with_params()`` or in the decorator of one method.

.. code-block:: python

    from descanso.transformers.response import ErrorRaiser

    def log_errors(response, call_next):
        try:
            return call_next(response)
        except Exception:
            print("rejected", response.status_code)
            raise

    # all methods log rejected responses
    rest = RestBuilder(
        error_raiser=AroundResponse(ErrorRaiser(), log_errors),
    )

    class Client(RequestsClient):
        # this method also measures reading of the body
        @rest.get(
            "users",
            response_body_pre_load=AroundResponse(JsonLoad(), measure),
        )
        def get_users(self) -> list[User]: ...

To put several middleware around one transformer, wrap it again. The last
wrapper runs first:

.. code-block:: python

    # runs `first`, then `second`, then JsonLoad
    decode = AroundResponse(AroundResponse(JsonLoad(), second), first)
    rest = RestBuilder(response_body_pre_load=decode)

Middleware of ``AroundResponse`` gets only the response. If it needs the
arguments or the request, use ``exchange_middleware`` instead, or write
a response transformer: its ``transform_response()`` gets them.

Creating models
------------------------------------

Models are created by the loader of the method. To wrap this step, write
a loader with a ``load()`` method that calls another loader:

.. code-block:: python

    class MeasuredLoader:
        def __init__(self, loader):
            self.loader = loader

        def load(self, data, class_):
            start = time.perf_counter()
            result = self.loader.load(data, class_)
            print("created in", time.perf_counter() - start)
            return result

    rest = RestBuilder(response_body_loader=MeasuredLoader(Retort()))

Steps without settings
------------------------------------

Some steps have no setting, for example building the URL or the JSON-RPC
request. To wrap them, use ``exchange_middleware``: it wraps the whole
HTTP request.


Your own steps
====================================

You can use the same tools in your own code:

* ``Around(step, middleware)`` makes a new step. It calls the middleware
  and passes ``step`` to it as ``call_next``.
* ``Pipeline([...])`` makes a step that calls the given steps one by one,
  each gets the result of the previous one. Use ``AsyncPipeline`` for async
  steps.

.. code-block:: python

    from descanso.middleware import Around, Pipeline

    def double(value):
        return value * 2

    def add_one(value, call_next):
        return call_next(value + 1)

    # add_one, then double: (1 + 1) * 2 = 4, then double again: 8
    step = Pipeline([Around(double, add_one), double])
    assert step(1) == 8
