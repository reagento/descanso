"""Descanso clients connected to the fake server."""

from httpx import AsyncClient, Client, MockTransport

from ..database import Database
from .clients import AsyncApi, Directory, SyncApi
from .server import FakeServer

BASE_URL = "http://test/"


def sync_api(db: Database) -> SyncApi:
    http = Client(transport=MockTransport(FakeServer(db).handle))
    return SyncApi(BASE_URL, http)


def async_api(db: Database) -> AsyncApi:
    http = AsyncClient(transport=MockTransport(FakeServer(db).handle))
    return AsyncApi(BASE_URL, http)


def directory(db: Database) -> Directory:
    http = Client(transport=MockTransport(FakeServer(db).handle))
    return Directory(BASE_URL, http)
