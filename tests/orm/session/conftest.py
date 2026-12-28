"""Sessions loading related models through Descanso clients."""

import pytest

from descanso.orm import AsyncSession, Registry, Session, loader
from ..database import Database
from ..mapping import COMMENTS_FORMAT, TAGS_FORMAT, Sources, make_registry
from ..store import Store
from .clients import Api
from .connections import make_async_session, make_sync_session


@pytest.fixture
def mappers() -> Registry:
    return make_registry(Sources(
        users=loader(Api.get_users, "ids", batch_size=100),
        users_by_email=loader(Store.get_users_by_email, "emails"),
        tags=loader(Api.get_tags, "ids", batch_size=500, result=TAGS_FORMAT),
        comments=loader(
            Api.get_comments,
            "parent_ids",
            batch_size=20,
            result=COMMENTS_FORMAT,
        ),
    ))


@pytest.fixture
def session(db: Database, mappers: Registry) -> Session:
    return make_sync_session(db, mappers)


@pytest.fixture
def async_session(db: Database, mappers: Registry) -> AsyncSession:
    return make_async_session(db, mappers)
