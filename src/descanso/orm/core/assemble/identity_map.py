"""Models loaded by a resolver, kept between its calls."""

from collections.abc import Sequence
from typing import TypeVar

_T = TypeVar("_T")


class IdentityMap:
    """Models loaded by a resolver, reused between its calls.

    Keeps models by primary key, complete collections of models by values
    of other keys, such as all comments of an article, and keys found by
    selects for values of their keys. Call `clear()` to load fresh data.
    """

    def __init__(self) -> None:
        self._models: dict[tuple[type, object], object] = {}
        self._collections: dict[
            tuple[type, str, object],
            tuple[object, ...],
        ] = {}
        self._transitions: dict[
            tuple[tuple[str, str], object],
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

    def find_transition(
        self,
        select: tuple[str, str],
        value: object,
    ) -> tuple[object, ...] | None:
        """Return keys found by a select for a value of a key.

        `select` is the name of the select and of the key.
        """
        return self._transitions.get((select, value))

    def add_transition(
        self,
        select: tuple[str, str],
        value: object,
        keys: Sequence[object],
    ) -> None:
        self._transitions.setdefault((select, value), tuple(keys))

    def clear(self) -> None:
        self._models.clear()
        self._collections.clear()
        self._transitions.clear()
