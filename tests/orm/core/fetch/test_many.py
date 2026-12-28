"""Methods of other clients made usable by sessions with `many`."""

import asyncio
from collections.abc import Awaitable

import pytest

from descanso.orm import Batch, many
from ...models import User
from ...store import Decoded, creator

ROWS = [{"id": 1, "name": "user1"}]


class UsersFuture(asyncio.Future[Batch[User]]):
    pass


class UsersTable:
    @many
    def get_users(self) -> Batch[User]:
        return Batch(User, ROWS, creator(User))

    @many
    async def get_users_async(self) -> Batch[User]:
        return Batch(User, ROWS, creator(User))

    @many
    def forward_users(self) -> Awaitable[Batch[User]]:
        return self._read_users()

    @many
    def schedule_users(self) -> asyncio.Task[Batch[User]]:
        return asyncio.ensure_future(self._read_users())

    @many
    def future_users(self) -> UsersFuture:
        future = UsersFuture()
        future.set_result(Batch(User, ROWS, creator(User)))
        return future

    async def _read_users(self) -> Batch[User]:
        return Batch(User, ROWS, creator(User))

    @many
    def get_decoded(self) -> Decoded:
        return Decoded(ROWS)


def test_direct_call():
    assert UsersTable().get_users() == [User(1, "user1")]


@pytest.mark.asyncio
async def test_direct_call_async():
    assert await UsersTable().get_users_async() == [User(1, "user1")]


@pytest.mark.asyncio
async def test_method_returning_awaitable():
    table = UsersTable()

    assert await table.forward_users() == [User(1, "user1")]
    assert await table.schedule_users() == [User(1, "user1")]
    assert await table.future_users() == [User(1, "user1")]
    assert table.forward_users.result_type == list[User]
    assert table.schedule_users.result_type == list[User]


def test_prepare():
    batch = UsersTable().get_users.prepare()

    assert batch.data == ROWS
    assert batch.result_type == list[User]


def test_declared_result():
    table = UsersTable()

    assert table.get_users.result_type == list[User]
    assert table.get_users_async.result_type == list[User]
    assert table.get_decoded.result_type is object
