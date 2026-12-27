from dataclasses import dataclass

import pytest

from descanso.orm import ConfigurationError, Registry, loader, relationship
from .api import Api


@dataclass
class Node:
    id: int
    parent: "Node"


@dataclass
class Leaf:
    id: int


def test_cycle():
    mappers = Registry()
    nodes = mappers.map_imperatively(
        Node,
        loaders={"id": loader(Api.get_users, "ids")},
        properties={
            "parent": relationship(
                Node,
                primaryjoin=lambda: nodes.c.parent_id == nodes.c.id,
            ),
        },
    )

    with pytest.raises(ConfigurationError, match="Node -> Node"):
        mappers.configure()


def test_unmapped_target():
    mappers = Registry()
    mappers.map_imperatively(
        Node,
        properties={
            "parent": relationship(Leaf, primaryjoin=lambda: ...),
        },
    )

    with pytest.raises(ConfigurationError):
        mappers.configure()


def test_reversed_condition():
    mappers = Registry()
    leaves = mappers.map_imperatively(
        Leaf,
        loaders={"id": loader(Api.get_users, "ids")},
    )
    nodes = mappers.map_imperatively(
        Node,
        properties={
            "parent": relationship(
                Leaf,
                primaryjoin=lambda: leaves.c.id == nodes.c.parent_id,
            ),
        },
    )

    with pytest.raises(ConfigurationError):
        mappers.configure()


def test_target_without_loader():
    mappers = Registry()
    leaves = mappers.map_imperatively(Leaf)
    nodes = mappers.map_imperatively(
        Node,
        properties={
            "parent": relationship(
                Leaf,
                primaryjoin=lambda: nodes.c.parent_id == leaves.c.id,
            ),
        },
    )

    with pytest.raises(ConfigurationError):
        mappers.configure()


def test_not_configured():
    mappers = Registry()
    mappers.map_imperatively(Leaf)

    with pytest.raises(ConfigurationError):
        mappers.mapper_for(Leaf)


def test_relationship_to_unknown_field():
    mappers = Registry()
    leaves = mappers.map_imperatively(
        Leaf,
        loaders={"id": loader(Api.get_users, "ids")},
    )
    nodes = mappers.map_imperatively(
        Node,
        properties={
            "parents": relationship(
                Leaf,
                primaryjoin=lambda: nodes.c.parent_id == leaves.c.id,
            ),
        },
    )

    with pytest.raises(ConfigurationError):
        mappers.configure()
