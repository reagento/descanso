from dataclasses import dataclass

from pydantic import BaseModel

from .api import Item


@dataclass
class ItemData:
    id: int
    name: str


class ItemModel(BaseModel):
    id: int
    name: str


def item_values(result: object) -> list[Item]:
    if not isinstance(result, list) or not all(
        isinstance(item, (ItemData, ItemModel)) for item in result
    ):
        message = "Expected a list of item models"
        raise TypeError(message)
    return [{"id": item.id, "name": item.name} for item in result]
