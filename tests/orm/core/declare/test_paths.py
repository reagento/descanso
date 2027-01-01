"""Paths to values of models in relationship conditions."""

from dataclasses import dataclass

import pytest

from descanso.orm import MissingFieldError, local, remote
from descanso.orm.core.declare.paths import JoinCondition


@dataclass
class Short:
    id: int | None


@dataclass
class Item:
    owner_id: int | None
    owner: Short
    tags: list[Short]
    _extend: dict[str, object]


def item() -> Item:
    return Item(
        owner_id=1,
        owner=Short(2),
        tags=[Short(3), Short(None), Short(4)],
        _extend={"id": 5},
    )


@pytest.mark.parametrize(
    ("condition", "values"),
    [
        pytest.param(local.owner_id == remote.id, [1], id="attribute"),
        pytest.param(local.owner.id == remote.id, [2], id="nested"),
        pytest.param(
            remote.id.in_(local.tags.each().id),
            [3, 4],
            id="each without nulls",
        ),
        pytest.param(
            local._extend.id == remote._id,  # noqa: SLF001
            [5],
            id="underscored names and mapping",
        ),
    ],
)
def test_values(condition: JoinCondition, values: list[object]):
    assert condition.local.values(item()) == values


def test_null_value():
    item = Item(None, Short(2), [], {})

    assert (local.owner_id == remote.id).local.values(item) == []


def test_missing_attribute():
    with pytest.raises(MissingFieldError) as error:
        (local.parent_id == remote.id).local.values(item())

    assert (error.value.model, error.value.field) == (Item, "parent_id")
