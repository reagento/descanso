"""Sessions over Descanso clients of the fake server."""

from collections.abc import Sequence

from httpx import AsyncClient, Client, MockTransport

from descanso.orm import AsyncSession, Registry, Session
from descanso.request import RequestTransformer
from descanso.response import ResponseTransformer
from ..database import Database
from ..store import Store
from .clients import AsyncApi, Directory, SyncApi
from .server import FakeServer

BASE_URL = "http://test/"


def sync_api(
    db: Database,
    transformers: Sequence[RequestTransformer | ResponseTransformer] = (),
) -> SyncApi:
    http = Client(transport=MockTransport(FakeServer(db).handle))
    return SyncApi(BASE_URL, http, transformers=transformers)


def directory(db: Database) -> Directory:
    http = Client(transport=MockTransport(FakeServer(db).handle))
    return Directory(BASE_URL, http)


def make_sync_session(
    db: Database,
    mappers: Registry,
    transformers: Sequence[RequestTransformer | ResponseTransformer] = (),
) -> Session:
    clients = {
        SyncApi: sync_api(db, transformers),
        Directory: directory(db),
        Store: Store(db),
    }
    return Session(mappers, clients)


def async_api(db: Database) -> AsyncApi:
    http = AsyncClient(transport=MockTransport(FakeServer(db).handle))
    return AsyncApi(BASE_URL, http)


def make_async_session(db: Database, mappers: Registry) -> AsyncSession:
    return AsyncSession(mappers, {AsyncApi: async_api(db), Store: Store(db)})
