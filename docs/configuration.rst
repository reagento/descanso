.. _configuration:

Configuration
**************************

Each request is processed as a pipeline of multiple ``Transformers``. The order is following:

1. Request transformers set on method
2. Default request transformers (e.g from ``RestBuilder``)
3. Request transformers set on a client
4. Response transformers set on method
5. Default response transformers (e.g from  ``RestBuilder``)
6. Response transformers set on a client

Request configuration
===========================

Query parameters
--------------------------

To mark a method parameter as a query parameter use ``Query(name)`` transformer.

To generate a query parameter dynamically use ``Query(name, template)``. Template can be a Python Format-string or a function. E.g.

.. code-block:: python

    from descanso.transformers.request import Query
    from descanso import RestBuilder

    rest = RestBuilder()

    def offset_from_page(page: int) -> int:
        return page*10


    class Client:
        @rest.get(
            "/",
            Query("body"),
            Query("limit", lambda: 10),
            Query("offset", offset_from_page)
            Query("name_re", "{short_name}.*")
        )
        def get(self, body: int, page: int, short_name: str):
            ...


In case you are using complex objects as query parameters you might want to have sem serialized properly.

Firstly, you need to set ``Dumper`` for conversion dataclasses into simple dicts. It is done by ``query_param_dumper`` parameter of ``RestBuilder`` or method itself.

.. code-block:: python

    from adaptix import Retort
    from descanso import RestBuilder


    rest = RestBuilder(
        query_param_dumper=Retort(),  # dumper for all methods
    )


    class Client:
        @rest.get(
            "/",
            query_param_dumper=Retort(),  # change dumper for single method
        )
        def foo(self, param: Model):
            ...


The next thing is to set the algorithm putting complex data into query. It is done by ``query_param_post_dump`` param.
You can select between:

* ``FormQuery`` (default for RestBuilder) - puts each list value and object field as a separate query parameter.
* ``DelimiterQuery`` - use delimiter to join values.
* ``DeepObjectQuery`` - use the form ``param[]`` for lists and ``param[field]`` for objects
* ``PhpStyleQuery`` - similar to ``DeepObjectQuery`` but uses list indices and can handle nested objects


Headers
-----------------------------------

Headers can be simply set in the same way as query parameters. Just use ``Header()`` transformer. The difference is that no additional processing is done automatically.

.. code-block:: python

    from descanso.transformers.request import Header
    from descanso import RestBuilder

    rest = RestBuilder()

    def offset_from_page(page: int) -> int:
        return page*10


    class Client:
        token = "xxx"

        @rest.get(
            "/",
            Header("Authorization", "Bearer {self.token}"),
            Query("X-MY_HEADER", lambda: "hello"),
        )
        def get(self):
            ...

Request body
-----------------------------------

To mark different parameter as a request body use ``Body(name)``

Body is also dumped from structure using ``Dumper`` set as ``request_body_dumper``. Do not forget to provide correct type hint on a method parameter.

After dumping body is converted to plain text using ``request_body_post_dump`` which is ``JsonDump`` by default for RestBuilder

.. code-block:: python

    from adaptix import Retort
    from descanso import RestBuilder


    rest = RestBuilder(
        request_body_dumper=Retort(),
        request_body_post_dump=JsonDump(),
    )


    class Client:
        @rest.post("/", Body("data"))
        def send_data(self, data: Model) -> None:
            ...


Response configuration
===========================

Response body
-------------------------------

You can change ``response_body_pre_load`` to load raw data to python structure than processed by ``Loader``.
By default, json is loaded using ``JsonLoad`` at status codes 200, 201, 202.


You can set ``response_body_loader`` to provide a ``Loader`` instance for converting structure to you dataclass or model according to a return type hint.

.. code-block:: python

    from adaptix import Retort
    from descanso import RestBuilder
    from descanso.transformers.request import JsonLoad


    rest = RestBuilder(
        response_body_loader=Retort(),
        response_body_pre_load=JsonLoad(),
    )


    class Client:
        @rest.get("/")
        def send_data(self) -> Response:
            ...


Use ``HttpResponse`` as the method's return type to get the full response.
The configured ``response_body_pre_load`` still runs. For methods that only need
the status or headers, set ``response_body_pre_load=None`` to skip JSON loading.


Response headers
-------------------------------

Use ``response.get_raw_header("Content-Type")`` on the returned ``HttpResponse``
or in a transformer to read a transport value without parsing headers.
Missing headers return ``None`` or the default you pass as the second argument.

.. code-block:: python

    content_type = response.get_raw_header("Content-Type", "application/octet-stream")

The first access to ``response.headers`` parses the headers into a
``kiss_headers.Headers`` object. Later accesses on the same response reuse it.
Use ``response.headers["Content-Type"]`` for a required header or
``response.headers.get("ETag")`` for an optional one.
The transport determines how repeated values are returned.

Type checkers reject changes to ``response.raw_headers``. At runtime,
the response uses the transport's original mapping without copying it.

Treat ``response.headers`` as read-only. Editing parsed headers can make their
values differ from what ``get_raw_header()`` returns. To set outgoing headers,
use the ``Header`` request transformer.

When creating an ``HttpResponse`` directly, pass the transport mapping as
``raw_headers=``.


Status code
------------------------

Status code checking is done by an ``ErrorRaiser`` class set as a ``error_raiser`` parameter.

You can join multiple transformers using ``|`` if you want different logic.

.. code-block:: python

    rest = RestBuilder(
        error_raiser=ErrorRaiser(codes=[422], need_body=True) | ErrorRaiser()
    )


API
===========================

.. autoclass:: descanso.RestBuilder
