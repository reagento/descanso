Migration from dataclass_rest
===========================================

Basic usage
---------------------

1. **Replace imports**

.. code-block:: python

    # dataclass-rest
    from dataclass_rest.http.requests import RequestsClient
    from dataclass_rest.http.aiohttp import AiohttpClient

    # descanso
    from descanso.http.requests import RequestsClient
    from descanso.http.aiohttp import AiohttpClient


2. **Create RestBuilder** for access to decorators.

.. code-block:: python

    # dataclass-rest
    from dataclass_rest import get

    class Client(RequestsClient):
        @get("/")
        def get_x(self) -> Model: ...

    # descanso
    from descanso import RestBuilder

    rest = RestBuilder()

    class Client(RequestsClient):
        @rest.get("/")
        def get_x(self) -> Model: ...


3. **Move factories from Client methods to RestBuilder**. As they are not reused across different purposes by default anymore.

.. code-block:: python

    # dataclass-rest
    class RealClient(RequestsClient):
        def _init_request_body_factory(self) -> Retort:
            return Retort(recipe=[
                name_mapping(name_style=NameStyle.CAMEL),
            ])

    # descanso
    retort = Retort(
        recipe=[
            name_mapping(name_style=NameStyle.CAMEL),
        ]
    )
    rest = RestBuilder(
        request_body_dumper=retort,
        response_body_loader=retort,
        query_param_dumper=retort,
    )


4. If you we changing **query parameter name** using ``Retort``, **map it manually**. You can do it per method or on the RestBuilder.

.. code-block:: python

    # dataclass-rest
    class RealClient(RequestsClient):
        def _init_request_args_factory(self) -> Retort:
            return Retort(recipe=[
                name_mapping(name_style=NameStyle.CAMEL),
            ])

        @get("/")
        def get_all(self, per_page: int) -> list[Model]: ...


    # descanso
    from descanso.request_transformers import Query

    class RealClient(RequestsClient):
        @rest.get("/", Query("perPage", "{per_page}"))
        def get_all(self, per_page: int) -> list[Model]: ...


5. **Replace** ``body_name`` with ``Body()``. You can do it per method or on the RestBuilder.

.. code-block:: python

    # dataclass-rest
    class RealClient(RequestsClient):
        @post("/", body_name="data")
        def get_all(self, data: Model) -> None: ...

    # descanso
    from descanso.transformers.request import Body

    class RealClient(RequestsClient):
        @rest.post("/", Body("data"))
        def get_all(self, data: Model) -> None: ...

6. **Replace** ``send_json=False`` with ``request_body_post_dump=None``. You can do it per method or on the RestBuilder.

.. code-block:: python

    # dataclass-rest
    class RealClient(RequestsClient):
        @post("/", send_json=False)
        def get_all(self, body: str) -> None: ...

    # descanso
    class RealClient(RequestsClient):
        @rest.post("/", request_body_post_dump=None)
        def get_all(self, body: str) -> None: ...


Custom client and method classes
-----------------------------------------

In ``dataclass_rest`` part of request processing was done in Client class while another one is located in BoundMethod. In descanso you have 2 main things:

1. The client's ``send_request()`` and ``asend_request()`` methods return context managers.
   Use ``with`` or ``async with`` to get the corresponding response wrapper.
2. Response Wrapper is an extension to ``HttpResponse`` which allows you to load body during response processing.

.. code-block:: python

    from descanso.request import HttpRequest

    with client.send_request(HttpRequest(method="GET", url="/status")) as response:
        print(response.status_code)

Earlier you had several reasons to override methods

1. **Authorization**. See :ref:`authorization`

2. **Handling 204**. With the default REST configuration, an empty 204 response
   returns ``None``. The default ``JsonLoad`` parses responses with status codes
   200, 201 and 202. Adding 204 to its codes makes an empty response raise
   ``JSONDecodeError``.

3. **Retrieving the raw body for errors**. Set
   ``error_raiser=ErrorRaiser(need_body=True)`` to read the response body before raising.


Handling 4xx and 5xx
-----------------------------

Use ``error_raiser`` to configure which HTTP statuses raise errors. Response
transformers passed as positional arguments to the method decorator run before
the error raiser. The ``response_body_pre_load`` stage runs after it.

To get parsed JSON from a 422 response in ``ClientError.body``, pass
``JsonLoad(codes=(422,))`` directly to the method decorator.

.. code-block:: python

    from descanso.transformers.response import JsonLoad

    class RealClient(RequestsClient):
        @rest.post("/items", JsonLoad(codes=(422,)))
        def create_item(self, body: dict[str, str]): ...
