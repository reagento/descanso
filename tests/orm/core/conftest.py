"""Resolvers reading the in-memory database without HTTP."""

import pytest

from descanso.orm import IdentityMap, Registry, loader
from descanso.orm.core.resolver import AsyncResolver, Resolver
from ..database import Database
from ..mapping import COMMENTS_FORMAT, TAGS_FORMAT, Sources, make_registry
from ..store import Store


@pytest.fixture
def mappers() -> Registry:
    return make_registry(Sources(
        users=loader(Store.get_users, "ids", batch_size=100),
        users_by_email=loader(Store.get_users_by_email, "emails"),
        tags=loader(
            Store.get_tags,
            "ids",
            batch_size=500,
            result=TAGS_FORMAT,
        ),
        comments=loader(
            Store.get_comments,
            "parent_ids",
            batch_size=20,
            result=COMMENTS_FORMAT,
        ),
    ))


@pytest.fixture
def store(db: Database) -> Store:
    return Store(db)


@pytest.fixture
def resolver(store: Store, mappers: Registry) -> Resolver:
    return Resolver(mappers, {Store: store}, IdentityMap())


@pytest.fixture
def async_resolver(store: Store, mappers: Registry) -> AsyncResolver:
    return AsyncResolver(mappers, {Store: store}, IdentityMap())
