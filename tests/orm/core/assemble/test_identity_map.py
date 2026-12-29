"""Reuse of loaded models between calls."""

import pytest

from descanso.orm import IdentityMap, MissingRelatedError, Registry
from descanso.orm.core.resolver import Resolver
from ...database import Database
from ...models import Article
from ...store import Echo, Store
from ..roots import call, resolve_all, resolve_one


def test_same_entity_is_reused(resolver: Resolver, db: Database):
    first = resolve_one(resolver, db.articles[0], Article)
    second = resolve_one(resolver, db.articles[0], Article)

    assert first is second
    assert db.calls == {"users": 2, "tags": 1, "comments": 1}


def test_clear(resolver: Resolver, db: Database):
    resolve_all(resolver, db.articles, Article)
    resolver.identity_map.clear()
    resolve_all(resolver, db.articles, Article)

    assert db.calls == {"users": 4, "tags": 2, "comments": 2}


def test_failed_call_is_not_cached(resolver: Resolver, db: Database):
    # article 1 is complete, article 2 lacks its author
    users = db.users
    db.users = [users[0], users[2]]
    with pytest.raises(MissingRelatedError):
        resolve_all(resolver, db.articles, Article)
    db.users = users
    db.articles[0]["title"] = "updated"

    result = resolve_all(resolver, db.articles, Article)

    assert result[0].title == "updated"


def test_identity_maps_are_isolated(store: Store, mappers: Registry):
    first, second = (
        Resolver(mappers, {Store: store}, IdentityMap()) for _ in range(2)
    )
    root = Echo(store.db.articles[0], Article)

    article = call(first, root)

    assert article == call(second, root)
    assert article is not call(second, root)
