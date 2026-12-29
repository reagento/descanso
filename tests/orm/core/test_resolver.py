"""Root calls, models by primary key and selection of clients."""

from collections.abc import Mapping, Sequence

import pytest

from descanso.orm import (
    AsyncMethodError,
    Batch,
    ClientNotFoundError,
    IdentityMap,
    Loader,
    PrimaryKeyLoaderError,
    Registry,
    UnmappedTypeError,
    UnsupportedModelError,
    loader,
    many,
)
from descanso.orm.core.resolver import AsyncResolver, Resolver
from ..database import Database
from ..models import Article, Invite, Post, PostMetadata, Tag, User
from ..store import Decoded, Store, users_batch
from .roots import call, resolve_all, resolve_one


class UsersTable:
    """Client with methods of different kinds, users are named after it."""

    def __init__(self, name: str = "user") -> None:
        self.name = name

    @many
    def by_ids(self, ids: Sequence[int], /) -> Batch[User]:
        return users_batch([{"id": i, "name": self.name} for i in ids])

    @many
    async def by_ids_async(self, ids: Sequence[int]) -> Batch[User]:
        return users_batch([{"id": i, "name": self.name} for i in ids])


class ReplicaTable(UsersTable):
    pass


class OverridingTable(UsersTable):
    @many
    def by_ids(self, ids: Sequence[int], /) -> Batch[User]:
        return users_batch([{"id": i, "name": "override"} for i in ids])


class AliasingTable(UsersTable):
    lookup = UsersTable.by_ids


class ConsumingTable:
    """Source whose model creation consumes the given record."""

    @many
    def by_ids(self, ids: Sequence[int]) -> Batch[User]:
        rows = [{"id": i, "name": "user"} for i in ids]
        return Batch(User, rows, self._create)

    def _create(self, row: Mapping[str, object]) -> User:
        assert isinstance(row, dict)
        return User(row.pop("id"), "user")


class TagsTable:
    @many
    def by_ids(self, ids: Sequence[int]) -> Batch[Tag]:
        return Batch(Tag, [], lambda row: Tag(1, "tag"))


def users_registry(by_ids: Loader) -> Registry:
    mappers = Registry()
    mappers.map_imperatively(User, loaders={"id": by_ids})
    mappers.configure()
    return mappers


def make_resolver(mappers: Registry, *tables: UsersTable) -> Resolver:
    clients = {type(table): table for table in tables}
    return Resolver(mappers, clients, IdentityMap())


def test_list_result(resolver: Resolver, db: Database):
    posts = [{"id": 1, "metadata": {"author_id": 2, "language": "ru"}}]

    result = resolve_all(resolver, posts, Post)

    assert result == [Post(1, PostMetadata("ru", User(2, "user2")))]
    assert db.calls == {"users": 1}


def test_unmapped_result(resolver: Resolver):
    result = resolve_one(resolver, {"id": 1, "name": "tag1"}, Tag)

    assert result == Tag(1, "tag1")


def test_sources_with_common_primary_key(resolver: Resolver):
    record = {"id": 1, "inviter_id": 1, "email": "user1@test"}

    invite = resolve_one(resolver, record, Invite)

    assert invite == Invite(1, User(1, "user1"), [User(1, "user1")])
    assert invite.inviter is invite.invitees[0]


def test_root_from_batch_method(
    resolver: Resolver,
    store: Store,
    expected_articles: list[Article],
):
    articles = call(resolver, store.get_articles)

    assert articles == expected_articles


def test_get(resolver: Resolver, db: Database):
    user = resolver.get(User, 2)

    assert user == User(2, "user2")
    assert resolver.get(User, 2) is user
    assert db.calls == {"users": 1}


def test_get_missing(resolver: Resolver):
    assert resolver.get(User, 100) is None


def test_get_without_primary_key_loader(resolver: Resolver):
    with pytest.raises(PrimaryKeyLoaderError) as error:
        resolver.get(Post, 1)

    assert error.value.model is Post


def test_get_unmapped(resolver: Resolver):
    with pytest.raises(UnmappedTypeError):
        resolver.get(Decoded, 1)


@pytest.mark.asyncio
async def test_get_async(async_resolver: AsyncResolver):
    user = await async_resolver.get(User, 2)

    assert user == User(2, "user2")
    assert await async_resolver.get(User, 2) is user


def test_positional_only_keys():
    mappers = users_registry(loader(UsersTable.by_ids, "ids"))

    user = make_resolver(mappers, UsersTable()).get(User, 1)

    assert user == User(1, "user")


@pytest.mark.asyncio
async def test_async_method():
    mappers = users_registry(loader(UsersTable.by_ids_async, "ids"))
    clients = {UsersTable: UsersTable()}
    resolver = AsyncResolver(mappers, clients, IdentityMap())

    assert await resolver.get(User, 1) == User(1, "user")


def test_async_method_of_sync_resolver():
    mappers = users_registry(loader(UsersTable.by_ids_async, "ids"))

    with pytest.raises(AsyncMethodError):
        make_resolver(mappers, UsersTable()).get(User, 1)


def test_inherited_method():
    mappers = users_registry(loader(UsersTable.by_ids, "ids"))

    user = make_resolver(mappers, ReplicaTable()).get(User, 1)

    assert user == User(1, "user")


def test_ambiguous_client():
    mappers = users_registry(loader(UsersTable.by_ids, "ids"))
    resolver = make_resolver(mappers, UsersTable(), ReplicaTable())

    with pytest.raises(ClientNotFoundError) as error:
        resolver.get(User, 1)

    assert error.value.candidates == [UsersTable, ReplicaTable]


def test_client_hint():
    by_ids = loader(UsersTable.by_ids, "ids", client=ReplicaTable)
    tables = (UsersTable(), ReplicaTable("replica"))

    user = make_resolver(users_registry(by_ids), *tables).get(User, 1)

    assert user == User(1, "replica")


def test_unregistered_client_hint():
    by_ids = loader(UsersTable.by_ids, "ids", client=ReplicaTable)
    resolver = make_resolver(users_registry(by_ids), UsersTable())

    with pytest.raises(ClientNotFoundError) as error:
        resolver.get(User, 1)

    assert error.value.client is ReplicaTable


def test_method_of_unregistered_class(store: Store):
    mappers = users_registry(loader(UsersTable.by_ids, "ids"))
    resolver = Resolver(mappers, {Store: store}, IdentityMap())

    with pytest.raises(ClientNotFoundError) as error:
        resolver.get(User, 1)

    assert error.value.candidates == []


def test_unregistered_client(resolver: Resolver):
    with pytest.raises(ClientNotFoundError) as error:
        resolver.client(UsersTable)

    assert error.value.client is UsersTable


def test_overridden_method():
    mappers = users_registry(loader(UsersTable.by_ids, "ids"))
    resolver = make_resolver(mappers, OverridingTable())

    with pytest.raises(ClientNotFoundError) as error:
        resolver.get(User, 1)

    assert error.value.candidates == []


def test_source_gets_copy_of_record():
    mappers = users_registry(loader(ConsumingTable.by_ids, "ids"))
    clients = {ConsumingTable: ConsumingTable()}
    resolver = Resolver(mappers, clients, IdentityMap())

    assert resolver.get(User, 1) == User(1, "user")


def test_source_of_other_model():
    mappers = users_registry(loader(TagsTable.by_ids, "ids"))
    resolver = Resolver(mappers, {TagsTable: TagsTable()}, IdentityMap())

    with pytest.raises(UnsupportedModelError) as error:
        resolver.get(User, 1)

    assert error.value.model is User


def test_overridden_method_of_registered_instance():
    mappers = users_registry(loader(UsersTable.by_ids, "ids"))
    clients = {UsersTable: OverridingTable()}
    resolver = Resolver(mappers, clients, IdentityMap())

    with pytest.raises(ClientNotFoundError):
        resolver.get(User, 1)


def test_method_of_unregistered_subclass():
    mappers = users_registry(loader(OverridingTable.by_ids, "ids"))
    clients = {UsersTable: OverridingTable()}
    resolver = Resolver(mappers, clients, IdentityMap())

    with pytest.raises(ClientNotFoundError):
        resolver.get(User, 1)


def test_inherited_method_with_alias():
    mappers = users_registry(loader(UsersTable.by_ids, "ids"))
    clients = {UsersTable: AliasingTable()}
    resolver = Resolver(mappers, clients, IdentityMap())

    assert resolver.get(User, 1) == User(1, "user")
