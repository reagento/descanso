"""Models loaded by a resolver, kept between its calls."""

from collections.abc import Sequence
from typing import TypeVar

_T = TypeVar("_T")


class IdentityMap:
    """Models loaded by a resolver, reused between its calls.

    Keeps models by primary key and complete collections of models by
    values of other loader keys, such as all comments of an article.
    Call `clear()` to load fresh data.
    """

    def __init__(self) -> None:
        self._models: dict[tuple[type, object], object] = {}
        self._collections: dict[
            tuple[type, str, object],
            tuple[object, ...],
        ] = {}

    def find(self, cls: type[_T], primary_key: object) -> _T | None:
        model = self._models.get((cls, primary_key))
        return model if isinstance(model, cls) else None

    def add(self, cls: type, primary_key: object, model: object) -> None:
        """Store a model unless another instance is stored for its key."""
        self._models.setdefault((cls, primary_key), model)

    def find_collection(
        self,
        cls: type,
        key: str,
        value: object,
    ) -> tuple[object, ...] | None:
        """Return primary keys of all models with the key value."""
        return self._collections.get((cls, key, value))

    def add_collection(
        self,
        cls: type,
        key: str,
        value: object,
        primary_keys: Sequence[object],
    ) -> None:
        self._collections[cls, key, value] = tuple(primary_keys)

    def clear(self) -> None:
        self._models.clear()
        self._collections.clear()
