JSON RPC
**************************

Use ``JsonRPCBuilder`` to decorate the methods of a JSON-RPC client. For
JSON-compatible arguments and results, a builder with the endpoint URL is enough.

.. code-block:: python

    from descanso import JsonRPCBuilder
    from descanso.http.requests import RequestsClient
    from descanso.transformers.request import Header

    jsonrpc = JsonRPCBuilder(url="/endpoint")

    class Client(RequestsClient):
        @jsonrpc
        def ping(self) -> str: ...

        @jsonrpc("echo", Header("X-Trace", "{trace_id}"))
        def echo(self, body: list[int], trace_id: str) -> list[int]: ...

A bare ``@jsonrpc`` uses the Python method name. Pass a string to set the RPC
method name explicitly. The builder generates a request ID by default.

The single argument left unused by other transformers becomes ``params``. Here,
``ping()`` omits ``params``, and ``echo([1], "abc")`` sends ``[1]`` as
``params`` and ``abc`` in the ``X-Trace`` header.

Set ``request_body_dumper`` to serialize request models and
``response_body_loader`` to convert JSON-RPC results to response models.

.. code-block:: python

    from adaptix import Retort
    from descanso import JsonRPCBuilder
    from descanso.http.requests import RequestsClient

    jsonrpc = JsonRPCBuilder(
        url="/endpoint",
        request_body_dumper=Retort(),
        response_body_loader=Retort(),
    )

    class Client(RequestsClient):
        @jsonrpc("methodname")
        def get(self, body: ParamsModel) -> ResultModel:
            ...

By default, HTTP 4xx responses raise ``ClientError`` and 5xx responses raise
``ServerError``. A parsed response with a mismatched ID raises
``JsonRPCIdMismatchError``. A JSON-RPC error with a matching ID raises
``JsonRPCError`` with its code, message and optional data.

Builder settings can also be supplied when applying the decorator.


API
===========================

.. autoclass:: descanso.JsonRPCBuilder
