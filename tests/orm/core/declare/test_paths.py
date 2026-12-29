"""Paths to fields of raw data in relationship conditions."""

from dataclasses import dataclass

from adaptix import P, Retort, as_is_loader

from descanso.orm import (
    Batch,
    IdentityMap,
    Registry,
    Relationship,
    loader,
    local,
    many,
    remote,
)
from descanso.orm.core.resolver import Resolver
from ..roots import call


@dataclass(frozen=True)
class Owner:
    name: str


@dataclass(frozen=True)
class Item:
    id: int
    owner: Owner


retort = Retort(recipe=[as_is_loader(P[Item].owner)])


class OwnersTable:
    """Document database client with `_id` keys."""

    @many
    def items(self) -> Batch[Item]:
        rows = [{"id": 1, "_extend": {"id": 5}}]
        return Batch(Item, rows, lambda row: retort.load(row, Item))

    @many
    def by_ids(self, ids: list[int]) -> Batch[Owner]:
        rows = [{"_id": key, "name": f"owner{key}"} for key in ids]
        return Batch(Owner, rows, lambda row: retort.load(row, Owner))


def test_underscored_field_names():
    mappers = Registry()
    mappers.map_imperatively(
        Item,
        properties={
            "owner": Relationship(
                Owner,
                local._extend.id == remote._id,  # noqa: SLF001
            ),
        },
    )
    mappers.map_imperatively(
        Owner,
        primary_key="_id",
        loaders={"_id": loader(OwnersTable.by_ids, "ids")},
    )
    mappers.configure()
    table = OwnersTable()
    resolver = Resolver(mappers, {OwnersTable: table}, IdentityMap())

    assert call(resolver, table.items) == [Item(1, Owner("owner5"))]
