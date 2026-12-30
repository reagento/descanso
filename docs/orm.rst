.. _orm:

Related models (ORM)
************************************

Often a response contains only an ID of a related object, and another
request is needed to get the object itself. ``descanso.orm`` makes these
requests for you: it collects IDs from all loaded objects, requests related
objects in batches, page by page or through search methods, and puts them
into your models.

Your client creates models as usual. A session finds IDs in them, loads
related models and sets them to the fields of relationships. Models and
clients do not depend on the ORM.


Quickstart
====================================

Suppose the API returns articles with an ID of the author:

.. code-block:: text

    GET /articles         [{"id": 1, "title": "Hello", "author_id": 42}]
    GET /users?ids=42     [{"id": 42, "name": "Alice"}]

Install ``adaptix`` and ``requests`` for this example:
``pip install adaptix requests``.

1. **Declare models.** Keep the ID of the author as a field, the session
   reads it. The field of the related object is filled by the session.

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
        author_id: int
        author: User

2. **Describe the mapping.** ``properties`` tell which fields are filled
   with related objects. ``local`` is the model of the mapper, ``remote`` is
   the related model. Here ``author_id`` of an article matches ``id`` of
   a user.

.. code-block:: python

    from descanso.orm import Registry, Relationship, local, remote

    mappers = Registry()
    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
        },
    )
    mappers.map_imperatively(User)
    mappers.configure()

3. **Declare the client.** The response has no author yet, so the model
   loader must skip this field and create the article without it.
   ``orm_recipe()`` makes such rules for ``adaptix`` from the mapping.

.. code-block:: python

    from adaptix import Retort
    from descanso import RestBuilder
    from descanso.http.requests import RequestsClient
    from descanso.orm.adaptix import orm_recipe

    rest = RestBuilder(response_body_loader=Retort(recipe=orm_recipe(mappers)))

    class Client(RequestsClient):
        @rest.get("articles")
        def get_articles(self) -> list[Article]: ...

        @rest.get("users")
        def get_users(self, ids: list[int]) -> list[User]: ...

4. **Declare a session.** Every ``source()`` tells which method returns
   which models. ``by`` tells how to request related models: here users
   are requested by ``id`` passing a list of IDs to the ``ids`` argument.

.. code-block:: python

    from descanso.orm import Session, source

    class BlogSession(Session):
        articles = source(Client.get_articles, model=Article)
        users = source(Client.get_users, model=User, by={"id": "ids"})

5. **Create the session and call its sources.**

.. code-block:: python

    from requests import Session as HttpSession

    client = Client("https://example.com/api/", HttpSession())
    session = BlogSession(mappers, clients={Client: client})

    articles = session.articles()
    print(articles[0].author.name)  # Alice

The session requests the articles, then authors of all articles in one
request. A direct ``client.get_articles()`` call still works and returns
articles without authors.


Relationships
====================================

The condition in ``Relationship`` reads fields of models and decides what is
set to the field of the relationship.

===============================  ==========================================  ==============================
Fields of the model              Condition                                   Field value
===============================  ==========================================  ==============================
``author_id: int``               ``local.author_id == remote.id``            one object
``tag_ids: list[int]``           ``remote.id.in_(local.tag_ids)``            list in the order of IDs
``id: int``                      ``local.id == remote.article_id``           list of all matching objects
``metadata.author_id: int``      ``local.metadata.author_id == remote.id``   one object
===============================  ==========================================  ==============================

* A condition is ``local.<path> == remote.<key>`` or
  ``remote.<key>.in_(local.<path>)``. ``<key>`` is one name without dots,
  ``<path>`` can be nested. Other forms fail in ``configure()``.
* The key in ``remote`` needs a source or a select with this key in ``by``.
* Comparison with the primary key of the related model gives one object,
  comparison with another key gives a list. ``in_()`` always gives a list.
* The primary key is ``id`` by default. Set another one in the mapping:
  ``mappers.map_imperatively(User, primary_key="uid")``. Otherwise
  ``local.author_id == remote.uid`` gives a list.
* A ``None`` ID means there is no related object: ``None`` or ``[]``.
* ``each()`` reads a field of every element of a list, it works only inside
  ``in_()``: ``remote.id.in_(local.tag_refs.each().id)``.

The key in ``properties`` can be a path, such as ``"metadata.author"``: the
session sets the ``author`` field of ``article.metadata``.

For example, comments of an article with their authors:

.. code-block:: python

    @dataclass
    class Comment:
        id: int
        article_id: int
        author_id: int
        author: User

    @dataclass
    class Article:
        id: int
        title: str
        author_id: int
        author: User
        comments: list[Comment]

    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
            "comments": Relationship(Comment, local.id == remote.article_id),
        },
    )
    mappers.map_imperatively(
        Comment,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
        },
    )

    class BlogSession(Session):
        ...  # sources of articles and users
        comments = source(
            Client.get_comments,  # add this method to the client
            model=Comment,
            by={"article_id": "article_ids"},
        )

Relationships are loaded level by level: authors and comments of all
articles first, then authors of comments which are not loaded yet. A user
loaded once is the same object in every model.

Fields not loaded yet
------------------------------------

The model is created before its related objects are loaded. Choose how
its fields of relationships look before that:

=====================================================  ==============================================
Field                                                  What to keep in mind
=====================================================  ==============================================
``author: User`` with ``orm_recipe()``                 The field holds ``Omitted()`` until it is set.
``author: User = dataclasses.field(init=False)``       Reading the field fails until it is set.
``author: User | None = None``                         ``None`` means both "not loaded" and "no author".
=====================================================  ==============================================

``orm_recipe(mappers)`` needs ``adaptix`` (``pip install adaptix``). It
creates models with ``Omitted()`` (``from adaptix import Omitted``) in
required fields of relationships and skips these fields when data is loaded
or dumped: send the key field, like ``author_id``, instead. It handles
direct fields. For a path like ``metadata.author`` give the field a default
value, such as ``author: User | None = None``, or write your own recipe. Models must allow setting their
fields, ``frozen=True`` is not supported.

.. note::

    ``descanso.orm.field`` used below in ``path=field.results`` is a path
    inside a response. It is not ``dataclasses.field``, import one of them
    under another name if you need both in one module.


Sources
====================================

``source(method, model=..., ...)`` declares a method of a client class as
a source of models.

================  ================================================================
Parameter         Meaning
================  ================================================================
``method``        Method of a client class: a Descanso method or any other one.
``model``         Type of models in responses of the method.
``path``          Path from a response to a model or a list of models,
                  ``field.results`` for example. By default it is the response.
``by``            Keys of the model and arguments receiving their values, see
                  `Passing keys`_. Without it the source is only called directly.
``pagination``    How to request pages, see `Pagination`_.
``build_kwargs``  Function building arguments of the method, see
                  `Building arguments`_.
================  ================================================================

A source keeps the shape of the response. For example, for a page with
metadata (the examples below use this ``client`` and ``session`` instead
of the ones from the quickstart):

.. code-block:: python

    from descanso.orm import OffsetPagination, field

    @dataclass
    class ArticlePage:
        results: list[Article]
        count: int

    class Client(RequestsClient):
        @rest.get("articles")
        def get_articles(
            self,
            category: str,
            offset: int = 0,
            limit: int = 50,
        ) -> ArticlePage: ...

        @rest.get("users")
        def get_users(self, ids: list[int]) -> list[User]: ...

    class BlogSession(Session):
        articles = source(
            Client.get_articles,
            model=Article,
            path=field.results,
            pagination=OffsetPagination(limit=50, total=field.count),
        )
        users = source(Client.get_users, model=User, by={"id": "ids"})

    client = Client("https://example.com/api/", HttpSession())
    session = BlogSession(mappers, clients={Client: client})


Passing keys
====================================

``by`` maps a key of the model to the argument receiving its values. The
session uses it to load related models, in ``session.get()`` and in
`Selects`_. Only unique keys of models not loaded yet are requested.

========================  ===========================================================
Value in ``by``           Calls for keys 10, 20 and 30
========================  ===========================================================
``"ids"``                 ``get_users(ids=[10, 20, 30])``
``batch("ids", size=2)``  ``get_users(ids=[10, 20])``, ``get_users(ids=[30])``
``single("id")``          ``get_user(id=10)``, ``get_user(id=20)``, ``get_user(id=30)``
========================  ===========================================================

A string is the same as ``batch()`` without ``size``: all keys in one list.
Use ``size`` if the API limits the number of IDs in a request.

One method can load models by several keys:

.. code-block:: python

    from descanso.orm import batch, single

    by={
        "id": batch("ids", size=100),
        "email": batch("emails", size=20),
        "username": single("username"),
    }

With ``single()`` a method returning a page of comments of one article
works too (this and the previous ``comments`` source are alternatives: one
session has one source per key). The session reads all pages for every article and gives an
empty list to an article without comments:

.. code-block:: python

    @dataclass
    class CommentPage:
        results: list[Comment]
        count: int

    class CommentClient(RequestsClient):
        @rest.get("articles/{article_id}/comments")
        def get_comments(
            self,
            article_id: int,
            offset: int = 0,
            limit: int = 50,
        ) -> CommentPage: ...

    class BlogSession(Session):
        ...
        comments = source(
            CommentClient.get_comments,
            model=Comment,
            path=field.results,
            by={"article_id": single("article_id")},
            pagination=OffsetPagination(limit=50, total=field.count),
        )


Calls
====================================

=====================================  ====================  ==========================================
Call                                   Result                Relationships are loaded
=====================================  ====================  ==========================================
``session.articles(...)``              type of the method    for the requested page
``session.articles.one(...)``          ``Article``           for the only model of all pages
``session.articles.all(...)``          ``list[Article]``     for models of all pages at once
``session.articles.iterate(...)``      iterator of models    for every page before its models
``session.articles.pages(...)``        iterator of pages     for every page before it is returned
``session.get(User, 42)``              ``User | None``       for a model not found in the cache
``session.populate(models)``           models                for models got without the session
=====================================  ====================  ==========================================

.. code-block:: python

    page = session.articles(category="python", offset=50, limit=25)
    print(page.count, page.results[0].author.name)

    articles = session.articles.all(category="python")  # all pages
    for article in session.articles.iterate(category="python"):
        print(article.title)  # the next page is requested when needed

    user = session.get(User, 42)  # by the source with `by` on `id`

    existing = client.get_articles(category="python")
    articles = session.populate(existing.results)

* A call keeps the arguments and the result type of the method. It
  requests one page: parameters of the first page come from ``pagination``,
  parameters you pass win. ``all()``, ``iterate()`` and ``pages()`` start
  from the same page, so ``all(offset=100, limit=20)`` skips the first 100
  items and reads pages of 20.
* ``one()`` fails with ``OneResultError`` if there is not exactly one model.
* ``get()`` returns ``None`` if the source has no such model.
* ``populate()`` and other calls return the models to use: a model loaded
  earlier is returned instead of a new copy with the same primary key.


Pagination
====================================

``pagination`` tells how to request pages. ``all()``, ``iterate()`` and
``pages()`` read all pages. To load related models the session reads all
pages for every batch of keys.

* ``OffsetPagination(limit, total=field...)`` passes ``offset`` and
  ``limit`` arguments. ``total`` is the path to the number of all items.
  The offset grows by the number of received items, so a server returning
  fewer items than ``limit`` is not a problem.
* ``CursorPagination(cursor=field...)`` passes the cursor of the next page
  to the ``cursor`` argument. For ``{"items": [...], "next": "abc"}`` use
  ``source(..., path=field.items, pagination=CursorPagination(field.next))``:
  the next call gets ``cursor="abc"``. ``None`` or ``""`` ends the
  selection, a response without ``next`` fails with ``ResponsePathError``.

Both have options for other names of arguments:
``OffsetPagination(limit=50, total=field.count, offset_param="skip",
limit_param="take")`` and ``CursorPagination(field.next, param="after")``.

Your own pagination
------------------------------------

For other schemes write a class with two methods:

* ``first_params()`` returns parameters of the first page.
* ``next_params(response, params, received)`` returns parameters of the next
  page or ``None`` after the last one. It gets the response of the page,
  all arguments of its request (filters and page parameters, before
  `Building arguments`_) and the number of received items: models of
  a source or keys of a select.

Returned parameters replace the ones of the previous request, other
arguments stay the same. For example, pages numbered from 1 while a page is
full:

.. code-block:: python

    from collections.abc import Mapping
    from descanso.orm import Pagination

    class PageNumbers(Pagination):
        def __init__(self, size: int) -> None:
            self.size = size

        def first_params(self) -> Mapping[str, object]:
            return {"page": 1, "size": self.size}

        def next_params(
            self,
            response: object,
            params: Mapping[str, object],
            received: int,
        ) -> Mapping[str, object] | None:
            page = params["page"]
            if not isinstance(page, int):
                raise TypeError(f"page must be int, got {page!r}")
            if received < self.size:
                return None
            return {"page": page + 1}

    class SearchClient(RequestsClient):
        @rest.get("users/search")
        def search_users(
            self, name: str, page: int = 1, size: int = 20,
        ) -> list[User]: ...

    class UserSession(Session):
        users = source(
            SearchClient.search_users,
            model=User,
            pagination=PageNumbers(size=20),
        )

    search_client = SearchClient("https://example.com/api/", HttpSession())
    user_session = UserSession(mappers, clients={SearchClient: search_client})
    users = user_session.users.all(name="a")

The session stops with ``RepeatedPageError`` if the same arguments are
requested again, before ``build_kwargs`` or, for plain values, lists and
dicts, after it. This catches broken pagination in most cases, but not
always: for example, if ``build_kwargs`` drops ``page`` and passes an
object, the server may return the first page forever. Pass all page
parameters to the method.


Building arguments
====================================

Sometimes the method takes filters and page parameters in another form,
for example in one object of a JSON-RPC call. ``build_kwargs`` is
a function building keyword arguments of the method:

.. code-block:: python

    from descanso import JsonRPCBuilder

    retort = Retort(recipe=orm_recipe(mappers))  # as in the quickstart
    rpc = JsonRPCBuilder(url="rpc", response_body_loader=retort)

    @dataclass
    class UserPage:
        results: list[User]
        count: int

    class Directory(RequestsClient):
        @rpc("users.search")
        def search(self, body: dict[str, object]) -> UserPage: ...

    class DirectorySession(Session):
        users = source(
            Directory.search,
            model=User,
            path=field.results,
            by={"id": "ids"},
            pagination=OffsetPagination(limit=50, total=field.count),
            build_kwargs=lambda ids, **page: {"body": {"ids": ids, **page}},
        )

Now the source takes the arguments of the function:
``session.users(ids=[10, 20])`` calls
``search(body={"ids": [10, 20], "offset": 0, "limit": 50})``. Page
parameters come through ``**page``, ``by`` names arguments of the
function. To load authors of articles the session calls the same function
with ``ids`` of authors.

* Arguments named like parameters of the method are passed to it
  directly, the function returns the other ones.
* A function without ``**page`` gets only the arguments it names. With
  ``**page`` it gets all other arguments, so a typo like ``ofset=5`` goes to
  the function too: check names there if you need it.
* An argument nobody takes, a returned argument the method does not have
  or one also passed directly fail before the request.
* Pagination gets arguments before the function, so ``OffsetPagination``
  sees ``offset`` even inside ``body``.


Selects
====================================

Some APIs search by a filter and return only IDs. ``select()`` declares
such a method as a step: it finds keys, and the session loads models by
them with another source. Selects can be chained.

.. code-block:: python

    from descanso.orm import select

    @dataclass
    class CommentSearch:
        ids: list[int]
        count: int

    class CommentClient(RequestsClient):
        @rest.get("comments/search")
        def search_comments(
            self, article_ids: list[int], offset: int = 0, limit: int = 50,
        ) -> CommentSearch: ...

        @rest.get("comments")
        def get_comments(self, ids: list[int]) -> list[Comment]: ...

    class SearchSession(Session):
        articles = source(Client.get_articles, model=Article)
        users = source(Client.get_users, model=User, by={"id": "ids"})
        search_comments = select(
            CommentClient.search_comments,
            model=Comment,
            keys=field.ids,
            by={"article_id": batch("article_ids", size=20)},
            pagination=OffsetPagination(limit=50, total=field.count),
        )
        comments = source(
            CommentClient.get_comments,
            model=Comment,
            by={"id": batch("ids", size=100)},
        )

To load ``Article.comments`` the session finds the step loading comments
by ``article_id``: the select. Then it passes found IDs to the step
loading comments by ``id``: the source. Comments in the cache are not
requested.

==================  ===================================================================
Parameter           Meaning
==================  ===================================================================
``keys``            Path to found keys: ``field`` for a list, ``field.ids``,
                    ``field.results.each().id`` for a field of every element.
``resolve_by``      The key of the next step, the primary key by default.
``group_by``        Path to the key of this select for every found key, see below.
others              Work like in ``source()``.
==================  ===================================================================

The session checks the chain when it is created: every select needs a next
step with ``by`` on its ``resolve_by`` key, and steps must not form a cycle.

Which comment belongs to which article
------------------------------------------

When several articles are searched at once, the session must know which
found comment belongs to which article. It uses the first possible way:

1. ``group_by``: the response names the article of every key, for example
   ``keys=field.results.each().id`` and
   ``group_by=field.results.each().article_id``. Keys of articles not
   requested by this call are skipped.
2. ``single()`` in ``by``: every call searches for one article.
3. The field of loaded models, here ``Comment.article_id``.

If none works, ``GroupingError`` is raised. With 1 or 2 the session does
not read ``Comment.article_id``, so the model may have no such field. The
condition ``local.id == remote.article_id`` is still needed: here
``article_id`` is just the name of the key in ``by``.

Several steps
------------------------------------

If a search returns external IDs, add a select resolving them:

.. code-block:: python

    @dataclass
    class CommentReference:
        external_id: str
        id: int

    class CommentDirectory(RequestsClient):
        @rest.get("comments/references")
        def search(self, article_id: int) -> list[str]: ...

        @rest.get("comments/resolve")
        def resolve(self, external_ids: list[str]) -> list[CommentReference]: ...

    class DirectorySearchSession(Session):
        articles = source(Client.get_articles, model=Article)
        users = source(Client.get_users, model=User, by={"id": "ids"})
        search_comments = select(
            CommentDirectory.search,
            model=Comment,
            keys=field,
            by={"article_id": single("article_id")},
            resolve_by="external_id",
        )
        resolve_comments = select(
            CommentDirectory.resolve,
            model=Comment,
            keys=field.each().id,
            group_by=field.each().external_id,
            by={"external_id": batch("external_ids", size=50)},
        )
        comments = source(
            CommentClient.get_comments,
            model=Comment,
            by={"id": batch("ids", size=100)},
        )

The order of comments is the order of the first search, even if other
steps return keys in another order. Keys found by a step for a key are
cached until ``identity_map.clear()``, so the same external IDs are not
resolved twice. Results of steps with ``build_kwargs`` are not reused by
other calls: the function may depend on data the session cannot compare.

Calling a select
------------------------------------

=======================================  ===================================================
Call                                     Result
=======================================  ===================================================
``session.search_comments(...)``         the response of one page, models are not loaded
``session.search_comments.pages(...)``   responses of all pages
``session.search_comments.keys(...)``    keys found on all pages
``session.search_comments.all(...)``     models with relationships in order of the search
``session.search_comments.iterate()``    models page by page
``session.search_comments.one(...)``     the only found model or ``OneResultError``
=======================================  ===================================================

.. code-block:: python

    comment_client = CommentClient("https://example.com/api/", HttpSession())
    search_session = SearchSession(
        mappers,
        clients={Client: client, CommentClient: comment_client},
    )
    count = search_session.search_comments(article_ids=[1]).count
    comments = search_session.search_comments.all(article_ids=[1])

A select without ``by`` can be called but is never used to load
relationships. Explicit calls do not mark the comments of an article as
complete: your filter may skip some of them.


Session and cache
====================================

A session keeps loaded models in ``session.identity_map``. Known models are
not requested again. Clear the cache to get fresh data:

.. code-block:: python

    session.identity_map.clear()

Different sessions never share models, even with the same clients.
Use one session per unit of work, such as a web request. The configured
mappers can be shared. Share clients only if their authentication and other
state are safe to reuse.

The session checks its sources and selects when it is created: every one
needs one registered client with its method, every relationship of their
models needs a source or a select with ``by``, every select needs a next
step. Errors are raised before the first request.


Async
====================================

Use ``AsyncSession`` with async clients, such as ``AsyncHttpxClient`` or
``AiohttpClient`` (``pip install httpx`` or ``aiohttp``). Sources are
declared the same way, but they name methods of the async client class, so
declare them again instead of reusing the ones of a sync client:

.. code-block:: python

    import httpx
    from descanso.http.httpx import AsyncHttpxClient
    from descanso.orm import AsyncSession

    class AsyncClient(AsyncHttpxClient):
        @rest.get("articles")
        async def get_articles(self) -> list[Article]: ...

        @rest.get("users")
        async def get_users(self, ids: list[int]) -> list[User]: ...

    class AsyncBlogSession(AsyncSession):
        articles = source(AsyncClient.get_articles, model=Article)
        users = source(AsyncClient.get_users, model=User, by={"id": "ids"})

    async def main() -> None:
        async with httpx.AsyncClient() as http:
            client = AsyncClient("https://example.com/api/", http)
            session = AsyncBlogSession(mappers, clients={AsyncClient: client})
            articles = await session.articles()
            async for article in session.articles.iterate():
                print(article.author.name)

Await calls, ``one()``, ``all()``, ``keys()``, ``get()`` and ``populate()``.
Use ``async for`` with ``iterate()`` and ``pages()``. Sync methods of other
clients, such as a repository of a local database, work in
``AsyncSession`` too.

Other clients
====================================

JSON-RPC methods work like REST methods. A method of any class can be
a source too, for example of a database. It returns models created as you
like:

.. code-block:: python

    class CommentsRepository:
        def get_comments(self, article_ids: list[int]) -> list[Comment]:
            rows = ...  # read rows
            return retort.load(rows, list[Comment])

    class BlogSession(Session):
        ...
        comments = source(
            CommentsRepository.get_comments,
            model=Comment,
            by={"article_id": "article_ids"},
        )

    session = BlogSession(
        mappers,
        clients={Client: client, CommentsRepository: CommentsRepository()},
    )

A session finds the client of a source by the class containing its method.
One operation can use sources of different clients.


Middleware and retries
====================================

A session calls methods as usual, so middleware of a method, such as
``RetryUnavailable``, works too (see :ref:`middleware`):

* the request of the called source is retried by its own middleware;
* related models are requested by their sources with their own middleware;
* if loading of related models fails, the call fails without sending its
  first request again. Call it again to retry everything.


Errors and limits
====================================

* **Failures.** If a request or a check fails before relationships are set,
  the cache and the models are not changed. Cached models are not updated
  by new responses.
* **Lazy calls.** ``iterate()`` and ``pages()`` store models of every page
  they return. An error of the next page does not undo them.
* **Cycles** of relationships are not supported.
* **Paths.** ``each()`` is allowed in ``keys`` and ``group_by`` of selects
  and inside ``in_()``. Some names are reserved, such fields cannot be read
  by a path: ``each`` and ``_steps`` in ``field``; ``each``, ``in_`` and
  ``_ref`` in ``local`` and ``remote``; names starting with ``__``.

Errors you may meet. ``ConfigurationError`` subclasses are raised by
``configure()``, by declarations and when a session is created,
``DataError`` subclasses report unexpected data.

=========================  ===============================================  ==============================================
Error                      When                                             What to do
=========================  ===============================================  ==============================================
``NotConfiguredError``     a session is created before ``configure()``      call ``mappers.configure()``
``ConditionError``         a condition has another form                     use ``local.x == remote.y`` or ``in_()``
``MissingSourceError``     no source or select loads a related model        add ``by`` with its key
``ClientNotFoundError``    no single registered client has the method       pass the client in ``clients``
``UnknownArgumentError``   ``by`` or ``build_kwargs`` names a wrong         fix the name
                           argument
``DuplicateSourceError``   two declarations load a model by one key         keep one of them
``MissingStepError``       a select has no next step                        add ``by`` for its ``resolve_by`` key
``StepCycleError``         selects resolve keys in a cycle                  fix ``resolve_by``
``PrimaryKeySourceError``  ``get()`` without a source by the primary key    add ``by`` for the primary key
``AsyncMethodError``       an async method in ``Session``                   use ``AsyncSession``
``MissingRelatedError``    a referenced object is not returned              check the data or the source
``GroupingError``          found keys cannot be matched with values         use ``single()`` or ``group_by``
``EmptyPageError``         a page is empty before ``total`` items           check ``total`` and the server
``RepeatedPageError``      the same page is requested again                 check your pagination
``OneResultError``         ``one()`` found another number of models         use ``all()``
=========================  ===============================================  ==============================================
