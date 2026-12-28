"""Registry configuration and validation of relationship conditions."""

from dataclasses import dataclass

import pytest

from descanso.orm.core.declare.mapping import Relationship
from descanso.orm.core.declare.paths import JoinCondition, local, remote
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    ConditionError,
    MissingLoaderError,
    NestedTargetKeyError,
    NotConfiguredError,
    RelationshipCycleError,
    UnmappedTargetError,
)
from descanso.orm.core.fetch.loader import loader
from ...store import Store


@dataclass
class Node:
    id: int
    parent: "Node"


@dataclass
class Leaf:
    id: int


def configure_parent(condition: JoinCondition, loader_key: str = "id") -> None:
    mappers = Registry()
    mappers.map_imperatively(
        Node,
        properties={"parent": Relationship(Leaf, condition)},
    )
    mappers.map_imperatively(
        Leaf,
        loaders={loader_key: loader(Store.get_users, "ids")},
    )
    mappers.configure()


def test_valid_condition():
    configure_parent(local.parent_id == remote.id)


@pytest.mark.parametrize(
    "condition",
    [
        pytest.param(remote.id == local.parent_id, id="reversed equality"),
        pytest.param(local.id == local.parent_id, id="local equality"),
        pytest.param(local.ids.in_(remote.id), id="reversed in"),
        pytest.param(local == remote.id, id="local without field"),
        pytest.param(remote.id.in_(local), id="in without field"),
        pytest.param(local.ids.each() == remote.id, id="equality with each"),
    ],
)
def test_invalid_condition(condition: JoinCondition):
    with pytest.raises(ConditionError) as error:
        configure_parent(condition)

    assert (error.value.owner, error.value.field) == (Node, "parent")
    assert error.value.condition == condition


def test_underscore_key():
    # document databases use fields like `_id`
    configure_parent(
        local.parent_id == remote._id,  # noqa: SLF001
        loader_key="_id",
    )


def test_nested_target_key():
    with pytest.raises(NestedTargetKeyError) as error:
        configure_parent(local.parent_id == remote.a.id)

    assert (error.value.target, error.value.key) == (Leaf, "a.id")


def test_target_without_loader():
    with pytest.raises(MissingLoaderError) as error:
        configure_parent(local.parent_uid == remote.uid)

    assert (error.value.target, error.value.key) == (Leaf, "uid")


def test_cycle():
    mappers = Registry()
    mappers.map_imperatively(
        Node,
        loaders={"id": loader(Store.get_users, "ids")},
        properties={
            "parent": Relationship(Node, local.parent_id == remote.id),
        },
    )

    with pytest.raises(RelationshipCycleError) as error:
        mappers.configure()

    assert error.value.models == [Node, Node]


def test_unmapped_target():
    mappers = Registry()
    mappers.map_imperatively(
        Node,
        properties={
            "parent": Relationship(Leaf, local.parent_id == remote.id),
        },
    )

    with pytest.raises(UnmappedTargetError) as error:
        mappers.configure()

    assert (error.value.target, error.value.key) == (Leaf, "id")


def test_not_configured():
    mappers = Registry()
    mappers.map_imperatively(Leaf)

    with pytest.raises(NotConfiguredError):
        mappers.mapper_for(Leaf)
