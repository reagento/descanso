"""Registry configuration and validation of relationship conditions."""

from collections.abc import Sequence
from dataclasses import dataclass

import pytest

from descanso.orm import Key
from descanso.orm.core.declare.mapping import Relationship
from descanso.orm.core.declare.paths import (
    JoinCondition,
    RelationPath,
    local,
    remote,
)
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.errors import (
    CompositePathError,
    ConditionError,
    KeyDeclarationError,
    KeyValueError,
    NestedTargetKeyError,
    NotConfiguredError,
    RelationshipCycleError,
    UnmappedTargetError,
)


@dataclass
class Node:
    id: int
    parent: "Node"


@dataclass
class Leaf:
    id: int


def configure_parent(condition: JoinCondition) -> Registry:
    mappers = Registry()
    mappers.map_imperatively(
        Node,
        properties={"parent": Relationship(Leaf, condition)},
    )
    mappers.map_imperatively(Leaf)
    mappers.configure()
    return mappers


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
    configure_parent(local.parent_id == remote._id)  # noqa: SLF001


def test_nested_target_key():
    with pytest.raises(NestedTargetKeyError) as error:
        configure_parent(local.parent_id == remote.a.id)

    assert (error.value.target, error.value.key) == (Leaf, "a.id")


def test_reachable_relationships():
    mappers = configure_parent(local.parent_id == remote.id)
    node, leaf = mappers.mapper_for(Node), mappers.mapper_for(Leaf)

    [(owner, relationship)] = mappers.reachable([Node])

    assert (owner, relationship.target) == (node, leaf)
    assert mappers.reachable([Leaf]) == []


def test_cycle():
    mappers = Registry()
    mappers.map_imperatively(
        Node,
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


@pytest.mark.parametrize(
    "keys",
    [
        [("code",)],
        [("code", "code")],
        "code",
        [("code", "group"), ("group", "code")],
    ],
    ids=[
        "one field", "repeated field", "string instead of keys",
        "two orders",
    ],
)
def test_wrong_unique_keys(keys: Sequence[Key]):
    with pytest.raises(KeyDeclarationError):
        Registry().map_imperatively(Leaf, unique_keys=keys)


def configure_composite(condition: JoinCondition) -> Registry:
    mappers = Registry()
    mappers.map_imperatively(
        Node,
        properties={"parent": Relationship(Leaf, condition)},
    )
    mappers.map_imperatively(Leaf, unique_keys=[("group", "code")])
    mappers.configure()
    return mappers


@pytest.mark.parametrize(
    "condition",
    [
        local["a", "b"] == remote["code", "group"],
        local["a", "b", "c"] == remote["group", "code"],
        remote["group", "code"].in_(local["a", "b"]),
        local["a", "a"] == remote["group", "code"],
        local.a == remote["code", "code"],
        local["a"] == remote["code"],
    ],
    ids=[
        "order", "size", "composite in_", "repeated local",
        "repeated remote", "one field",
    ],
)
def test_wrong_composite_condition(condition: JoinCondition):
    with pytest.raises(ConditionError):
        configure_composite(condition)


@pytest.mark.parametrize(
    "condition",
    [
        local["a", "b"] == remote["group", "code"],
        local.pair == remote["group", "code"],
        remote["group", "code"].in_(local.pairs),
        local["a", "b"] == remote["code", "other"],
    ],
    ids=["composite", "tuple field", "in_", "not unique"],
)
def test_composite_condition(condition: JoinCondition):
    configure_composite(condition)


@pytest.mark.parametrize(
    "side",
    [local, remote],
    ids=["local", "remote"],
)
def test_composite_key_not_at_root(side: RelationPath):
    with pytest.raises(CompositePathError):
        _ = side.node["a", "b"]
    with pytest.raises(CompositePathError):
        _ = side["a", "b"].node


@dataclass
class Member:
    id: int
    group: object
    code: object


def test_unhashable_composite_value():
    mapper = Registry().map_imperatively(
        Member, unique_keys=[("group", "code")],
    )

    with pytest.raises(KeyValueError):
        mapper.unique_values(Member(id=1, group=1, code=["a"]))
