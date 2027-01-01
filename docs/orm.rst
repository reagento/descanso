.. _orm:

Related models (ORM)
************************************

Often a response contains only an ID of a related object, and another
request is needed to get the object itself. ``descanso.orm`` makes these
requests for you: it collects IDs from loaded models, requests related
models in batches and puts them into fields of your models.

Models and clients do not depend on the ORM: your client creates models as
usual, a *session* finds IDs in them, loads related models and sets them.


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
   with related models. ``local`` is the model of the mapping, ``remote``
   is the related model. Here ``author_id`` of an article matches ``id`` of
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

Call ``configure()`` once after all mappings: it checks them, a session
needs a configured registry.

3. **Declare the client.** The response has no author yet, so the model
   loader must skip this field. ``orm_recipe()`` makes such rules for
   ``adaptix`` from the mapping, see `Fields not loaded yet`_.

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
   which models. ``by`` tells how to request models by a key: here users
   are requested by ``id``, the list of IDs goes to the ``ids`` argument.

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

The session requests the articles, then the authors of all articles in one
request. A direct ``client.get_articles()`` call still works and returns
articles without authors.


Mapping
====================================

Relationships
------------------------------------

A condition of ``Relationship`` tells which field of the model holds the
key and which key of the related model it matches:

===============================  ==========================================  ==============================
Fields of the model              Condition                                   Value of the relationship
===============================  ==========================================  ==============================
``author_id: int``               ``local.author_id == remote.id``            one model
``tag_ids: list[int]``           ``remote.id.in_(local.tag_ids)``            list in the order of IDs
``id: int``                      ``local.id == remote.article_id``           list of all matching models
===============================  ==========================================  ==============================

* ``==`` with the primary key or a `unique key <Unique keys_>`_ gives one
  model, ``==`` with another key gives a list. ``in_()`` always gives
  a list.
* A ``None`` key means there is no related model: ``None`` or ``[]``.
* The related model needs a source or a select with the key of ``remote``
  in ``by``, see `Passing keys`_.

For example, articles with comments, comments with authors:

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

    mappers = Registry()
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
    mappers.map_imperatively(User)
    mappers.configure()

    class Client(RequestsClient):
        ...  # get_articles() and get_users() of the quickstart

        @rest.get("comments")
        def get_comments(self, article_ids: list[int]) -> list[Comment]: ...

    class BlogSession(Session):
        ...  # articles and users of the quickstart
        comments = source(
            Client.get_comments,
            model=Comment,
            by={"article_id": "article_ids"},
        )

Relationships are loaded level by level: authors and comments of all
articles first, then authors of comments which are not loaded yet. A user
loaded once is the same object in every model.

Nested fields and lists
------------------------------------

``local`` may read a nested field, ``remote`` is always one field of the
related model:

* ``local.metadata.author_id == remote.id`` reads
  ``article.metadata.author_id``;
* ``remote.id.in_(local.tag_refs.each().id)`` reads ``id`` of every element
  of ``article.tag_refs``, ``each()`` works only inside ``in_()``;
* the key in ``properties`` may be a path too: ``"metadata.author"`` sets
  the ``author`` field of ``article.metadata``.

Fields not loaded yet
------------------------------------

A model is created before its related models are loaded. Choose how its
fields of relationships look before that:

=====================================================  ==============================================
Field                                                  What to keep in mind
=====================================================  ==============================================
``author: User`` with ``orm_recipe()``                 The field holds ``Omitted()`` until it is set.
``author: User = dataclasses.field(init=False)``       Reading the field fails until it is set.
``author: User | None = None``                         ``None`` means both "not loaded" and "no author".
=====================================================  ==============================================

``orm_recipe(mappers)`` needs ``adaptix`` (``pip install adaptix``):

* it creates models with ``Omitted()`` (``from adaptix import Omitted``) in
  required fields of relationships;
* it skips these fields when data is loaded or dumped: send the key field,
  like ``author_id``, instead;
* it handles direct fields only. For a path like ``metadata.author`` give
  the field a default value, such as ``author: User | None = None``, or
  write your own recipe.

Models must allow setting their fields, ``frozen=True`` is not supported.

Primary key
------------------------------------

A model is identified by its primary key: two responses with user 42 give
one object. The primary key is ``id`` by default, set another one in the
mapping:

.. code-block:: python

    mappers.map_imperatively(User, primary_key="uid")

Unique keys
------------------------------------

Other fields finding one model are declared in ``unique_keys``. A string is
one field, a tuple of names is a composite key. In this separate example an
email is unique in the whole system and a username only inside a tenant:

.. code-block:: python

    @dataclass
    class User:
        id: int
        email: str
        tenant_id: int
        username: str

    @dataclass
    class Post:
        id: int
        tenant_id: int
        author_name: str
        editor_email: str
        author: User
        editor: User

    mappers = Registry()
    mappers.map_imperatively(
        User,
        unique_keys=("email", ("tenant_id", "username")),
    )
    mappers.map_imperatively(
        Post,
        properties={
            "author": Relationship(
                User,
                local["tenant_id", "author_name"]
                == remote["tenant_id", "username"],
            ),
            "editor": Relationship(User, local.editor_email == remote.email),
        },
    )
    mappers.configure()

* ``author`` and ``editor`` are single models. ``local.author_name ==
  remote.username`` would give a list: a username alone is not unique.
* ``local["a", "b"]`` and ``remote["a", "b"]`` are fields of a composite
  key, compared by position. Write them right after ``local`` or
  ``remote``, fields of ``remote`` in the order of ``unique_keys``.
* A value of a composite key is a tuple, such as ``(7, "alex")``. For
  a list of pairs write ``remote["tenant_id", "username"].in_(local.pairs)``.
* If a part of the local key is ``None``, there is no related model.

Sources load models by unique keys like by the primary key, see
`Composite keys in by`_. A model loaded by any key is found by all its
keys, see `Cache`_.

Sources
====================================

Declaring a source
------------------------------------

``source(method, model=..., ...)`` declares a method of a client class as
a source of models:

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
================  ================================================================

A source keeps the shape of the response. For example, a page of articles
with the number of all articles (``Article`` and ``User`` are the models of
`Relationships`_):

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

.. note::

    ``descanso.orm.field`` is a path inside a response. It is not
    ``dataclasses.field``: import one of them under another name if you
    need both in one module.

Passing keys
------------------------------------

``by`` maps a key of the model to the argument receiving its values. The
session uses it to load related models, in ``session.get()`` and in steps
of `Selects`_. Known models and complete collections are not requested
again, repeated keys are sent once.

========================  ===========================================================
Value in ``by``           Calls for keys 10, 20 and 30
========================  ===========================================================
``"ids"``                 ``get_users(ids=[10, 20, 30])``
``batch("ids", size=2)``  ``get_users(ids=[10, 20])``, ``get_users(ids=[30])``
``single("id")``          ``get_user(id=10)``, ``get_user(id=20)``, ``get_user(id=30)``
========================  ===========================================================

A string is the same as ``batch()`` without ``size``: all keys in one list.
Use ``size`` if the API limits the number of IDs in a request.

A dict for ``by`` declared apart from the call is annotated as
``dict[Key, str | KeyArgument]`` (both from ``descanso.orm``).

Several keys
------------------------------------

One method can load models by several keys:

.. code-block:: python

    from descanso.orm import batch, single

    by={
        "id": batch("ids", size=100),
        "email": batch("emails", size=20),
        "username": single("username"),
    }

One key with pages
------------------------------------

A method may return a page of comments of one article. Declare it with
``single()`` and ``pagination``: the session reads all pages for every
article and gives an empty list to an article without comments. This
source replaces the ``comments`` source of `Relationships`_: a session has
one source per key.

.. code-block:: python

    @dataclass
    class CommentPage:
        results: list[Comment]
        count: int

    class ArticleCommentClient(RequestsClient):
        @rest.get("articles/{article_id}/comments")
        def get_comments(
            self,
            article_id: int,
            offset: int = 0,
            limit: int = 50,
        ) -> CommentPage: ...

    class BlogSession(Session):
        ...  # sources of Declaring a source
        comments = source(
            ArticleCommentClient.get_comments,
            model=Comment,
            path=field.results,
            by={"article_id": single("article_id")},
            pagination=OffsetPagination(limit=50, total=field.count),
        )

Composite keys in by
------------------------------------

A composite key in ``by`` is the tuple of names of `Unique keys`_, the
method gets tuples. For the users of that example, with pairs sent in
a JSON body:

.. code-block:: python

    from descanso.orm import batch
    from descanso.transformers.request import Body

    retort = Retort(recipe=orm_recipe(mappers))
    rest = RestBuilder(
        request_body_dumper=retort, response_body_loader=retort,
    )

    class UserClient(RequestsClient):
        @rest.get("users")
        def get_users_by_email(self, emails: list[str]) -> list[User]: ...

        @rest.post("users/search", Body("accounts"))
        def get_users_by_account(
            self, accounts: list[tuple[int, str]],
        ) -> list[User]: ...

    class UserSession(Session):
        by_email = source(
            UserClient.get_users_by_email, model=User, by={"email": "emails"},
        )
        by_account = source(
            UserClient.get_users_by_account,
            model=User,
            by={("tenant_id", "username"): batch("accounts")},
        )

``get_users_by_account`` gets ``accounts=[(7, "alex"), (8, "alex")]``, the
server gets ``[[7, "alex"], [8, "alex"]]``. A returned model counts as found
only if its own key matches the requested one.

Pagination
------------------------------------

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

A page requested again with the same arguments fails with
``RepeatedPageError``, so a broken pagination does not loop forever.

Your own pagination
------------------------------------

For other schemes write a class with two methods:

* ``first_params()`` returns parameters of the first page.
* ``next_params(response, params, received)`` returns parameters of the next
  page or ``None`` after the last one. It gets the response of the page,
  all arguments of its call (filters and page parameters) and the number
  of received items: models of a source or keys of a select.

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

    class UserSearchSession(Session):
        users = source(
            SearchClient.search_users,
            model=User,
            pagination=PageNumbers(size=20),
        )

``users.all(name="a")`` calls ``search_users(name="a", page=1, size=20)``,
then pages 2, 3 and so on until a page has fewer than 20 users.

Filters in one object
------------------------------------

A method gets filters and page parameters as arguments. If the API wants
them in one object, for example ``params`` of a JSON-RPC call, declare
``**params``: Python collects the arguments into one dict, and
``JsonRPCBuilder`` sends it as ``params``:

.. code-block:: python

    from descanso import JsonRPCBuilder

    retort = Retort(recipe=orm_recipe(mappers))
    rpc = JsonRPCBuilder(url="rpc", response_body_loader=retort)

    @dataclass
    class UserPage:
        results: list[User]
        count: int

    class Directory(RequestsClient):
        @rpc("users.search")
        def search(self, **params: object) -> UserPage: ...

    class DirectorySession(Session):
        users = source(
            Directory.search,
            model=User,
            path=field.results,
            by={"id": "ids"},
            pagination=OffsetPagination(limit=50, total=field.count),
        )

``session.users(ids=[10, 20])`` calls
``search(ids=[10, 20], offset=0, limit=50)``, the server gets
``{"ids": [10, 20], "offset": 0, "limit": 50}``. Related users are loaded
the same way.

``by`` may name any argument of such a method, so a typo is sent to the
server. To check names and types with mypy, annotate the arguments with
a ``TypedDict``: ``**params: Unpack[SearchParams]``.

Other clients
------------------------------------

JSON-RPC methods work like REST methods. A method of any class can be
a source too, for example of a database. It returns models created as you
like:

.. code-block:: python

    class CommentsRepository:
        def get_comments(self, article_ids: list[int]) -> list[Comment]:
            rows = ...  # read rows
            return retort.load(rows, list[Comment])

    class BlogSession(Session):
        ...  # sources of Declaring a source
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


Calling the session
====================================

=====================================  ====================  ==========================================
Call                                   Result                Relationships are loaded
=====================================  ====================  ==========================================
``session.articles(...)``              type of the method    for the requested page
``session.articles.one(...)``          ``Article``           for the only model of all pages
``session.articles.all(...)``          ``list[Article]``     for models of all pages at once
``session.articles.iterate(...)``      iterator of models    for every page before it is read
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
* Use the returned models: new models get their relationships in place,
  but a model loaded earlier is returned instead of a new copy with the
  same primary key. This is true for ``populate()`` too.

get() by a unique key
------------------------------------

``get()`` finds a model by its primary key, ``by`` names a `unique key
<Unique keys_>`_ instead. Fields of a composite key are in the order of
``unique_keys``:

.. code-block:: python

    user = session.get(User, "alex@example.org", by="email")
    user = session.get(User, (7, "alex"), by=("tenant_id", "username"))

A key which is neither primary nor unique fails with ``NotUniqueKeyError``.
``get()`` returns ``None`` if there is no such model. After ``get()`` by
a unique key the session remembers the missing model: the next ``get()``
returns ``None`` without a request, and a relationship with this key fails
with ``MissingRelatedError``. This lasts until a model with the key is
loaded or the cache is cleared.


Cache
====================================

A session keeps loaded models in ``session.identity_map``:

* **Models.** A known model is not requested again. A model loaded by any
  of its keys is found by all of them: after loading user 10 by ``id`` the
  session finds it by its email or pair without requests, in
  relationships, ``get()`` and steps of selects.
* **Collections.** Complete collections loaded for relationships, such as
  all comments of an article, are kept too, so the next load of the
  relationship sends no request, even for an empty collection.
* **Missing models** found by ``get()`` with a unique key, see
  `get() by a unique key`_.

Calls of sources and selects made by you always send requests. They never
mark a collection as complete: your filter may skip some items.

Values of unique keys must not repeat. If two models with different primary
keys have the same unique key, in one response or with a model of the
cache, the operation fails with ``UniqueKeyConflictError`` and changes
nothing.

The cache does not compare arguments of methods. If data may change, for
example after a write or when permissions of the client change, clear the
cache or create a new session:

.. code-block:: python

    session.identity_map.clear()

Different sessions never share models, even with the same clients. Use one
session per unit of work, such as a web request. The configured mappers can
be shared. Share clients only if their authentication and other state are
safe to reuse.


Selects
====================================

Some APIs search by a filter and return only IDs. ``select()`` declares
such a method as a step: it finds keys, and the session loads models by
them with another source. Selects can be chained.

.. code-block:: python

    from descanso.orm import OffsetPagination, batch, field, select, single, source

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

To load ``Article.comments`` of `Relationships`_ the session finds the step loading comments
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
relationship still uses ``local.id == remote.article_id``: it names the key
``article_id`` which the select has in ``by``.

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
steps return keys in another order. Within one operation keys found by
a step are reused, so the same external IDs are not resolved twice. The
next operation resolves them again, comments already in the cache are not
requested.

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
relationships.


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

* Await calls, ``one()``, ``all()``, ``keys()``, ``get()`` and
  ``populate()``. Use ``async for`` with ``iterate()`` and ``pages()``.
* Sync methods of other clients, such as a repository of a local database,
  work in ``AsyncSession`` too.
* Every call of a method runs as a separate ``asyncio`` task: cancelling
  the operation reaches it even if the client catches ``CancelledError``,
  and context variables set by the client inside the call are not visible
  after it.


Concurrent calls
====================================

By default a session calls methods one by one. Pass ``executor`` to run
independent calls at the same time. This example uses ``Client`` and
``BlogSession`` of `Declaring a source`_:

.. code-block:: python

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=4) as executor:
        session = BlogSession(
            mappers,
            clients={Client: client},
            executor=executor,
        )
        articles = session.articles.all(category="python")

* Your clients, repositories and middleware are called from other threads,
  so they must be thread-safe.
* The session itself is not thread-safe: call one session from one thread.
* Do not call a session from a task of its own pool: the task waits for
  places of the pool and may stop it.
* A session never closes an executor: close the pool yourself, for example
  with ``with`` as above.

AsyncioExecutor
------------------------------------

For ``AsyncSession`` use ``AsyncioExecutor``. One executor can be shared by
several sessions of one event loop, calls of all of them wait for its free
places:

.. code-block:: python

    import asyncio
    import httpx
    from descanso.orm import AsyncioExecutor

    async def main() -> None:
        async with httpx.AsyncClient() as http:
            client = AsyncClient("https://example.com/api/", http)
            executor = AsyncioExecutor(max_workers=4)
            clients = {AsyncClient: client}
            first = AsyncBlogSession(mappers, clients, executor=executor)
            second = AsyncBlogSession(mappers, clients, executor=executor)

            # at most 4 calls of both sessions run at once
            first_articles, second_articles = await asyncio.gather(
                first.articles(),
                second.articles(),
            )

    asyncio.run(main())

* Create it inside the event loop, for example in ``main()``, and do not
  reuse it in another loop. It needs no closing.
* Calls above the limit wait in the event loop.
* Sync methods of other clients take places of the limit too. They run in
  the event loop thread and block it while they work.

What runs at the same time
------------------------------------

``max_workers`` limits calls of client methods running at once:

* one call is one request of one page, with its middleware and retries;
* all requests of the session count: sources, selects, ``get()``,
  ``populate()`` and related models. Calls of clients made without the
  session do not;
* waiting for other calls takes no place, so loading works even with
  ``max_workers=1``.

Within one operation, such as ``session.articles.all()``:

* **Batches of keys** of one step run at the same time. For 250 unknown
  users and ``batch("ids", size=100)`` there are three requests of 100,
  100 and 50 IDs. With ``max_workers=2`` two of them start at once, the
  third one starts when any of them finishes. Pages of every batch are read
  one after another.
* **Different related models** of one level, such as authors and comments
  of articles, are loaded at the same time. Several keys of one model, such
  as ``User.id`` and ``User.email``, are loaded one after another: users
  found by the first one are not requested again.
* **Steps of a select chain** wait for all batches of the previous step,
  other related models are loaded meanwhile.
* ``iterate()`` and ``pages()`` request the next page only when you ask
  for it.

Results are applied in the same order as without an executor: the order of
models, repeats and the choice of the first copy of a model do not depend
on which call finishes first.

Failures and cancellation
------------------------------------

If a call fails or the operation is cancelled, the session stops sending
new calls and cancels calls which have not started. Then the original error
or ``CancelledError`` is raised:

* a call already running in ``ThreadPoolExecutor`` cannot be stopped, the
  session waits for it;
* in ``AsyncSession`` running calls are cancelled too and the session waits
  until they finish, even if it is cancelled again: a client hanging in its
  cleanup keeps the operation waiting.

A failed operation stores nothing in the cache, other operations using the
same executor keep working.

Your own executor
------------------------------------

An executor needs one method, ``submit(fn)``. It gets a function without
arguments calling a method of a client and returns a future of its result
at once, before the call finishes. The session waits for these futures and
cancels them, so they must be real futures:

* for ``Session`` it returns ``concurrent.futures.Future``, ``fn()`` is
  usually called in another thread;
* for ``AsyncSession`` ``fn()`` returns a coroutine, ``submit`` returns an
  ``asyncio.Future`` of its result.

For example, a sync executor logging calls and an async one without
a limit:

.. code-block:: python

    import asyncio
    from concurrent.futures import ThreadPoolExecutor

    class LoggingExecutor:
        def __init__(self, pool: ThreadPoolExecutor) -> None:
            self.pool = pool

        def submit(self, fn):
            print("call", fn)
            return self.pool.submit(fn)

    class UnlimitedExecutor:
        def submit(self, fn):
            return asyncio.ensure_future(fn())

    with ThreadPoolExecutor(max_workers=4) as pool:
        session = BlogSession(
            mappers,
            clients={Client: client},
            executor=LoggingExecutor(pool),
        )


Middleware and retries
====================================

A session calls methods as usual, so middleware of a method, such as
``RetryUnavailable``, works too (see :ref:`middleware`):

* the request of the called source is retried by its own middleware;
* related models are requested by their sources with their own middleware;
* if loading of related models fails, the call fails: its own request is
  not sent again. Call it again to repeat all requests.


Errors and limits
====================================

Limits
------------------------------------

* **Failures.** A failed operation changes neither the cache nor the models
  passed to it, see also lazy calls below. Cached models are not updated by
  new responses.
* **Lazy calls.** ``iterate()`` and ``pages()`` store models of every page
  they return. An error of the next page does not undo them.
* **One session, several operations.** Concurrent operations of one async
  session may request the same models twice. Which copy is kept depends on
  which operation finishes first. Sharing an executor between sessions is
  safe.
* **Cycles** of relationships are not supported.
* **Reserved names.** Fields with these names cannot be read by a path:
  ``each`` and ``_steps`` in ``field``; ``each``, ``in_`` and ``_ref`` in
  ``local`` and ``remote``; names starting with ``__``.

Configuration errors
------------------------------------

Subclasses of ``ConfigurationError`` report mistakes of declarations. Most
of them are raised by ``configure()``, by declarations, by
``AsyncioExecutor`` and when a session is created, before the first
request. ``KeySourceError`` and ``NotUniqueKeyError`` are raised by
``get()`` with a key the session cannot find models by. The session checks that every source and select has one
registered client, every relationship has a source and every select has
a next step.

.. list-table::
    :header-rows: 1
    :widths: 30 70

    * - Error
      - When
    * - ``NotConfiguredError``
      - A session is created before ``mappers.configure()``.
    * - ``ConditionError``
      - A condition is not ``local.x == remote.y`` or
        ``remote.y.in_(local.x)``, or fields of a composite key are wrong.
    * - ``NestedTargetKeyError``
      - ``remote`` has a path like ``remote.meta.id``: use one name.
    * - ``CompositePathError``
      - ``local.x["a", "b"]`` or ``local["a", "b"].x``: write
        ``local["a", "b"]`` right after the side.
    * - ``RelationshipCycleError``
      - Relationships form a cycle.
    * - ``KeyDeclarationError``
      - A wrong key in ``unique_keys``, ``by`` or ``resolve_by``: a composite
        key needs two or more different fields, one set of fields is declared
        unique once, ``unique_keys`` is a list and not a string.
    * - ``MissingSourceError``
      - No source or select has ``by`` with the key of a related model.
    * - ``ClientNotFoundError``
      - Not exactly one registered client has the method: pass it in
        ``clients``.
    * - ``UnknownArgumentError``
      - ``by`` names an argument the method does not have.
    * - ``DuplicateSourceError``
      - Two declarations load a model by one key: keep one of them.
    * - ``MissingStepError``
      - A select has no next step: add ``by`` for its ``resolve_by`` key.
    * - ``StepCycleError``
      - Selects resolve keys in a cycle.
    * - ``NonPositiveLimitError``
      - A batch size, a page limit or ``max_workers`` is not above zero.
    * - ``KeySourceError``
      - ``get()`` by a key without a source with this key in ``by``.
    * - ``NotUniqueKeyError``
      - ``get(by=...)`` with a key which is neither primary nor unique.

Errors of declarations which are also ``TypeError``:

.. list-table::
    :header-rows: 1
    :widths: 30 70

    * - Error
      - When
    * - ``UnmappedTypeError``
      - A model of a source or of ``populate()`` is not mapped.
    * - ``AsyncMethodError``
      - An async method is used in ``Session``: use ``AsyncSession``.

Data errors
------------------------------------

Subclasses of ``DataError`` report unexpected data of responses or models.

.. list-table::
    :header-rows: 1
    :widths: 30 70

    * - Error
      - When
    * - ``MissingRelatedError``
      - A related model referenced by a key is not returned by its source.
    * - ``MissingFieldError``
      - A model has no value of its primary key or of a key field.
    * - ``ResponsePathError``
      - ``path`` or a path of pagination is missing in a response.
    * - ``UnexpectedValueError``
      - ``path``, ``keys`` or ``group_by`` leads to a value of another type.
    * - ``GroupingError``
      - Found keys cannot be matched with searched values: use ``single()``
        or ``group_by``, see `Which comment belongs to which article`_.
    * - ``KeyValueError``
      - A value of a composite key has another size or an unhashable item.
    * - ``UniqueKeyConflictError``
      - Models with different primary keys have one value of a unique key.
    * - ``OneResultError``
      - ``one()`` found not exactly one model.
    * - ``EmptyPageError``
      - A page is empty before ``total`` items are received.
    * - ``RepeatedPageError``
      - The same page is requested again.
