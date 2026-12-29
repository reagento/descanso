.. _orm:

Related models (ORM)
************************************

Often a response contains only an ID of a related object, and another
request is needed to get the object itself. ``descanso.orm`` makes these
requests for you: it collects IDs from all loaded objects, requests related
objects in batches and puts them into your models.

The mapping is described separately from the models and clients, in the
style of SQLAlchemy imperative mapping. Your dataclasses and client methods
stay unchanged.


Quickstart
====================================

Suppose the API returns articles with an ID of the author:

.. code-block:: text

    GET /articles         [{"id": 1, "title": "Hello", "author_id": 42}]
    GET /users?ids=42     [{"id": 42, "name": "Alice"}]

1. **Declare models.** A related object is an ordinary required field.

.. code-block:: python

    from dataclasses import dataclass

    @dataclass
    class User:
        id: int
        name: str

    @dataclass
    class Article:
        id: int
        title: str
        author: User

2. **Configure a model loader.** It is any object with
   ``load(data, type)``. For an article it gets the response with the
   ready author, such as ``{"id": 1, "title": "Hello", "author_id": 42,
   "author": User(...)}``, and must keep the ``User`` instance as is.
   With ``adaptix``, use ``as_is_loader`` on such fields.

.. code-block:: python

    from adaptix import P, Retort, as_is_loader

    model_loader = Retort(recipe=[as_is_loader(P[Article].author)])

3. **Declare the client** as usual.

.. code-block:: python

    from descanso import RestBuilder
    from descanso.http.requests import RequestsClient

    rest = RestBuilder(response_body_loader=model_loader)

    class Client(RequestsClient):
        @rest.get("articles")
        def get_articles(self) -> list[Article]: ...

        @rest.get("users")
        def get_users(self, ids: list[int]) -> list[User]: ...

4. **Describe the mapping.**

   * ``loaders`` tell how to request a model. The key is a field of the
     response used to match objects, here ``id`` of a user. ``loader()``
     takes the client method and the name of its argument receiving a list
     of keys.
   * ``properties`` tell which fields are filled with related objects.
     ``local`` is the response of the mapped model, ``remote`` is the
     related model. Here ``author_id`` of an article matches ``id`` of
     a user.
   * Call ``configure()`` after all mappings, otherwise calls through
     a session fail with ``NotConfiguredError``.

.. code-block:: python

    from descanso.orm import Registry, Relationship, loader, local, remote

    mappers = Registry()
    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
        },
    )
    mappers.map_imperatively(
        User,
        loaders={"id": loader(Client.get_users, "ids", batch_size=100)},
    )
    mappers.configure()

5. **Create a session.** ``clients`` binds client classes used in loaders
   to their instances.

.. code-block:: python

    from requests import Session as HttpSession
    from descanso.orm import Session

    client = Client("https://example.com/api/", HttpSession())
    session = Session(mappers, clients={Client: client})

6. **Call methods through the session.**

.. code-block:: python

    articles = session[Client].get_articles()
    print(articles[0].author.name)  # Alice

The session requests the articles, then authors of all articles in one
request. Each record needs a non-null primary key, ``id`` by default.

The client itself does not change. A direct ``client.get_articles()`` call
does not load authors, so it cannot create ``Article`` from this response.


Relationships
====================================

The condition in ``Relationship`` decides which objects are loaded and what
is put into the field.

=============================  ===============================================  ==============================
Response of the model          Condition                                        Field value
=============================  ===============================================  ==============================
``"author_id": 42``            ``local.author_id == remote.id``                 one object
``"author": {"id": 42}``       ``local.author.id == remote.id``                 one object
``"tag_ids": [3, 1, 3]``       ``remote.id.in_(local.tag_ids)``                 list in the order of IDs
``"tags": [{"id": 3}]``        ``remote.id.in_(local.tags.each().id)``          list in the order of objects
``"id": 1``                    ``local.id == remote.article_id``                list of all matching objects
=============================  ===============================================  ==============================

* ``remote.<key>`` must be a key of ``loaders`` of the related model.
* Comparison with the primary key of the related model gives one object,
  comparison with another key gives a list. ``in_()`` always gives a list.
* A ``null`` value means there is no related object: ``None`` or ``[]``.

For example, to load comments of articles with their authors, where
``GET /comments?article_ids=1`` returns
``[{"id": 7, "article_id": 1, "text": "Nice", "author": {"id": 42}}]``,
edit the quickstart: replace the models and the model loader in steps 1–2,
create ``rest`` with the new loader and add a method in step 3, replace the
``Article`` mapping and add the ``Comment`` mapping in step 4.

.. code-block:: python

    @dataclass
    class Comment:
        id: int
        text: str
        author: User

    @dataclass
    class Article:
        id: int
        title: str
        author: User
        comments: list[Comment]

    model_loader = Retort(
        recipe=[
            as_is_loader(P[Article].author),
            as_is_loader(P[Article].comments),
            as_is_loader(P[Comment].author),
        ],
    )

    class Client(RequestsClient):
        ...  # methods from the quickstart

        @rest.get("comments")
        def get_comments(self, article_ids: list[int]) -> list[Comment]: ...

    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
            "comments": Relationship(Comment, local.id == remote.article_id),
        },
    )
    mappers.map_imperatively(
        Comment,
        loaders={"article_id": loader(Client.get_comments, "article_ids")},
        properties={
            "author": Relationship(User, local.author.id == remote.id),
        },
    )

Relationships are loaded level by level: authors and comments of all
articles first, then authors of comments which are not loaded yet. A user
loaded once is the same object in every model.

The key in ``properties`` can be a path:

.. code-block:: python

    # {"id": 1, "metadata": {"author_id": 42, "language": "en"}}
    properties = {
        "metadata.author": Relationship(
            User,
            local.metadata.author_id == remote.id,
        ),
    }

The model loader then gets ``metadata`` with all its fields and ``author``.


Session and cache
====================================

A session keeps loaded models in ``session.identity_map``. Calling
``get_articles()`` again still requests the articles, but known related
models are reused instead of requested.

``session.get()`` returns a model by its primary key. A known model is
returned without requests, an unknown one is requested by the loader of
the primary key. ``None`` means that the source has no such model.

.. code-block:: python

    author = session.get(User, 42)
    assert author is articles[0].author

Clear the cache to get fresh data:

.. code-block:: python

    session.identity_map.clear()

Different sessions never share models, even with the same clients.
Use one session per unit of work, such as a web request, so cached models
are not reused across requests. The configured mappers can be shared.
Share clients only if their authentication and other state are safe to
reuse.


Async
====================================

For async clients keep the same methods and mapping, use an async client
class, such as ``AiohttpClient``, and ``AsyncSession``:

.. code-block:: python

    from descanso.http.aiohttp import AiohttpClient
    from descanso.orm import AsyncSession

    class Client(AiohttpClient):
        ...  # methods from the quickstart

    # create mappers for this Client as in step 4

    client = Client("https://example.com/api/", aiohttp_session)
    session = AsyncSession(mappers, clients={Client: client})
    articles = await session[Client].get_articles()
    author = await session.get(User, 42)

``Session`` works with sync clients, ``AsyncSession`` with async ones.
A client of the other kind raises ``AsyncMethodError`` or
``SyncMethodError``. Sync methods made with ``many`` can still load related
models in ``AsyncSession`` (see `Any client`_).

Calls of one ``AsyncSession`` may run concurrently, for example with
``asyncio.gather()``. They can request the same models twice, the first
created instance is kept.


Response format and pagination
====================================

By default a loader method must return a list of objects. Use ``result``
if the list is inside another object or is split into pages. ``field``
describes a path inside the response.

.. code-block:: python

    from descanso.orm import Collection, OffsetPagination, field

    class Client(RequestsClient):
        ...

        # {"data": {"users": [...]}}
        @rest.get("users")
        def get_users(self, ids: list[int]) -> dict: ...

        # {"results": [...], "count": 73}
        @rest.get("comments")
        def get_comments(
            self,
            article_ids: list[int],
            offset: int = 0,
            limit: int = 50,
        ) -> dict: ...

    loader(
        Client.get_users,
        "ids",
        result=Collection(field.data.users),
    )
    loader(
        Client.get_comments,
        "article_ids",
        batch_size=20,
        result=OffsetPagination(
            limit=50,
            items=field.results,
            total=field.count,
        ),
    )

``batch_size`` limits the number of keys in one request. Every batch is read
page by page until all objects are received. ``OffsetPagination`` passes
``offset`` and ``limit`` arguments to the method.

The session uses ``result`` to load related objects and models requested
by ``session.get()``. A method called through the session returns what it
declares, for example a single page.

For other pagination schemes write your own ``ResponseFormat``.
``first_params()`` returns arguments of the first request. ``extract()``
returns a ``ResponsePage`` with objects of a response and arguments of the
next request, they are ``None`` on the last page. For example, for cursor
pagination:

.. code-block:: python

    from collections.abc import Mapping

    from descanso.orm import ResponseFormat, ResponsePage

    class CursorPagination(ResponseFormat):
        """Pages like {"items": [...], "next": "abc"}, next page by cursor."""

        def first_params(self) -> Mapping[str, object]:
            return {}

        def extract(
            self,
            response: object,
            params: Mapping[str, object],
        ) -> ResponsePage:
            assert isinstance(response, dict)
            cursor = response["next"]
            next_params = {"cursor": cursor} if cursor else None
            return ResponsePage(response["items"], next_params)

    class Client(RequestsClient):
        ...

        @rest.get("comments")
        def get_comments(
            self,
            article_ids: list[int],
            cursor: str | None = None,
        ) -> dict: ...

    loader(Client.get_comments, "article_ids", result=CursorPagination())


Other sources
====================================

Users in these examples come from another source. In step 4 replace the
``User`` mapping with the one below, before ``mappers.configure()``.

JSON-RPC
------------------------------------

Methods of ``JsonRPCBuilder`` work like REST methods. The key argument is
the argument becoming ``params``:

.. code-block:: python

    from descanso import JsonRPCBuilder

    rpc = JsonRPCBuilder(url="rpc", response_body_loader=model_loader)

    class Directory(RequestsClient):
        @rpc("users.get")
        def get_users(self, body: list[int]) -> list[User]: ...

    mappers.map_imperatively(
        User,
        loaders={"id": loader(Directory.get_users, "body")},
    )

Add the client to the session:
``clients={Client: client, Directory: directory}``.

Any client
------------------------------------

A method of any class can be a source, for example of a database. Mark it
with ``many`` and return ``Batch``: the model, decoded rows and a function
creating a model from a row with ready related objects.

.. code-block:: python

    from descanso.orm import Batch, many

    class UsersTable:
        @many
        def by_ids(self, ids: list[int]) -> Batch[User]:
            rows = ...  # read rows as dicts
            return Batch(User, rows, self._create_user)

        def _create_user(self, row: dict) -> User:
            return model_loader.load(row, User)

    mappers.map_imperatively(
        User,
        loaders={"id": loader(UsersTable.by_ids, "ids")},
    )

Add the client to the session:
``clients={Client: client, UsersTable: UsersTable()}``. Calls such as
``session[UsersTable].by_ids([42])`` load relationships of users too, and
``UsersTable().by_ids([42])`` returns users at once.

For ``AsyncSession`` make the method ``async def``. A sync method made with
``many`` works there too as a loader of related models, for example to read
a local database. Call async methods through ``AsyncSession``: the types of
its client methods are the types of the client.

A session finds the client by the class containing the method. If several
classes contain it, pass ``client=`` to ``loader()``.


Middleware and retries
====================================

Middleware of a method, such as ``RetryUnavailable``, works in calls through
a session too (see :ref:`middleware`). Set it in the builder as usual:

.. code-block:: python

    from descanso.retry import RetryUnavailable

    rest = RestBuilder(
        response_body_loader=model_loader,
        middleware=[RetryUnavailable(max_attempts=3, delay=0.5)],
    )

``RetryUnavailable`` works with ``Session`` and ``AsyncSession``. It wraps
only the request of its method:

* the request of the called method is retried by its own middleware;
* related models are requested by their loader methods with their own
  middleware;
* if loading of related models fails, the first request is not sent again.


How it works
====================================

* **A call through a session** has two steps. First the method prepares
  the response: it sends the request with all its middleware and decodes
  the body. Then the result is created. The session wraps this step with
  ``LoadRelationships`` middleware (``AsyncLoadRelationships`` in
  ``AsyncSession``), you do not set it yourself.
* **What is loaded.** ``LoadRelationships`` loads related models if the
  type of the result is a mapped model or a list of them,
  ``EXTRA_RESPONSE_TYPE`` of a call included. Other results are created as
  the client does it. Attributes which are not methods are taken from the
  client as is.
* **Primary key.** It is ``id`` by default, pass ``primary_key`` to
  ``map_imperatively()`` to change it. Models with the same class and
  primary key are the same object, even if they come from different sources.
* **Model creation.** The ORM does not read fields of your models and does
  not create them. Each model is created once by the source of its first
  record: the response body loader of a Descanso method or the function in
  ``Batch``. Extra fields of the response, such as ``author_id``, are passed
  to it too.
* **Response transformers** of a client run before the response body
  loader in calls through a session, so they receive decoded JSON. In
  direct calls they run after it.


Errors and limits
====================================

* **Failures.** If any request or model creation fails, nothing of this call
  is cached. Cached models are not updated by new responses.
* **Errors.** ``ConfigurationError`` subclasses report a wrong mapping,
  ``DataError`` subclasses report unexpected data of a source, for example
  ``MissingRelatedError`` if an object with a referenced ID is not returned.
* **Cycles** of relationships are not supported.
