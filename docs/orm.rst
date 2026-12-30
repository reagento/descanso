.. _orm:

Related models (ORM)
************************************

Often a response contains only an ID of a related object, and another
request is needed to get the object itself. ``descanso.orm`` makes these
requests for you: it collects IDs from all loaded objects, requests related
objects in batches and puts them into your models.

Your client creates models as usual. A session finds IDs in them, loads
related models and sets them to the fields of relationships. Models and
clients do not depend on the ORM.


Quickstart
====================================

Suppose the API returns articles with an ID of the author:

.. code-block:: text

    GET /articles         [{"id": 1, "title": "Hello", "author_id": 42}]
    GET /users?ids=42     [{"id": 42, "name": "Alice"}]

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

* The field in ``remote`` needs a source with this field in ``by``.
* Comparison with the primary key of the related model gives one object,
  comparison with another field gives a list. ``in_()`` always gives a list.
* A ``None`` ID means there is no related object: ``None`` or ``[]``.
* ``each()`` reads a field of every element of a list:
  ``remote.id.in_(local.tag_refs.each().id)``.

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
        ...
        comments = source(
            Client.get_comments,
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

=============================================  ==============================================
Field                                          What to keep in mind
=============================================  ==============================================
``author: User`` with ``orm_recipe()``         The field holds ``Omitted()`` until it is set.
``author: User = field(init=False)``           Reading the field fails until it is set.
``author: User | None = None``                 ``None`` means both "not loaded" and "no author".
=============================================  ==============================================

``orm_recipe(mappers)`` creates models with ``Omitted()`` in required fields
of relationships and skips these fields when data is loaded or dumped:
send the key field, like ``author_id``, instead. It handles
direct fields, a path like ``metadata.author`` needs your own recipe. Models
must allow setting their fields, ``frozen=True`` is not supported.


Sources
====================================

``source(method, model=..., ...)`` declares a method of a client class as
a source of models.

==============  ==================================================================
Parameter       Meaning
==============  ==================================================================
``method``      Method of a client class: a Descanso method or any other one.
``model``       Type of models in responses of the method.
``path``        Path from a response to a model or a list of models,
                ``field.results`` for example. By default it is the response.
``by``          Fields of the model and arguments of the method receiving lists
                of their values. Without it the source is only called directly.
``batch_size``  The largest number of values in one request.
``pagination``  How to request pages, see `Pagination`_.
==============  ==================================================================

A source keeps the shape of the response. For example, for a page with
metadata:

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

    class BlogSession(Session):
        articles = source(
            Client.get_articles,
            model=Article,
            path=field.results,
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

* A call keeps the arguments and the result type of the method.
* ``one()`` fails with ``OneResultError`` if there is not exactly one model.
* ``get()`` returns ``None`` if the source has no such model.
* ``populate()`` and other calls return the models to use: a model loaded
  earlier is returned instead of a new copy with the same primary key.


Pagination
====================================

``pagination`` of a source tells how to request the next page. It is used
by ``all()``, ``iterate()``, ``pages()`` and to load related models: every
batch of IDs is read page by page.

* ``OffsetPagination(limit, total=field...)`` passes ``offset`` and
  ``limit`` arguments. ``total`` is the path to the number of all models.
* ``CursorPagination(cursor=field...)`` passes the cursor of the next page
  to the ``cursor`` argument, an empty cursor ends the selection.

For other schemes write your own ``Pagination``: ``first_params()`` returns
arguments of the first page, ``next_params()`` gets a response, arguments
of its request and the number of received models and returns arguments of
the next page or ``None``.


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

The session checks its sources when it is created: every source needs one
registered client with its method, every relationship of their models needs
a source with ``by``. Errors are raised before the first request.


Async
====================================

Use ``AsyncSession`` with async clients. Declarations of sources are the
same, so they can be shared by a common base class:

.. code-block:: python

    from descanso.orm import AsyncSession

    class BlogSources:
        articles = source(Client.get_articles, model=Article)
        users = source(Client.get_users, model=User, by={"id": "ids"})

    class AsyncBlogSession(BlogSources, AsyncSession):
        pass

    session = AsyncBlogSession(mappers, clients={Client: async_client})
    articles = await session.articles()
    async for article in session.articles.iterate():
        ...

Sync methods of other clients, such as a repository of a local database,
work in ``AsyncSession`` too.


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
* if loading of related models fails, the first request is not sent again.


Errors and limits
====================================

* **Failures.** If a request or a check fails before relationships are set,
  the cache and the models are not changed. Cached models are not updated
  by new responses.
* **Lazy calls.** ``iterate()`` and ``pages()`` store models of every page
  they return. An error of the next page does not undo them.
* **Errors.** ``ConfigurationError`` subclasses report a wrong mapping or
  wrong sources, ``DataError`` subclasses report unexpected data, for
  example ``MissingRelatedError`` if an object with a referenced ID is not
  returned.
* **Cycles** of relationships are not supported.
