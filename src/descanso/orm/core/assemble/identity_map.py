"""Models loaded by a resolver, kept between its calls."""

from collections.abc import Sequence
from typing import TypeVar

from descanso.orm.core._key import Key

_T = TypeVar("_T")

# a value of a unique key of a model class: (class, key, value)
UniqueValue = tuple[type, Key, object]


class IdentityMap:
    """Models loaded by a resolver, reused between its calls.

    Keeps models by primary key and by values of their unique keys,
    values of unique keys known to have no model and complete collections
    of models by values of other keys, such as all comments of an article.
    They are reused without comparing arguments of methods: call `clear()`
    to load fresh data when they may change.
    """

    def __init__(self) -> None:
        self._models: dict[tuple[type, object], object] = {}
        self._unique: dict[UniqueValue, object] = {}
        self._absent: set[UniqueValue] = set()
        self._collections: dict[
            tuple[type, Key, object],
            tuple[object, ...],
        ] = {}

    def find(self, cls: type[_T], primary_key: object) -> _T | None:
        model = self._models.get((cls, primary_key))
        return model if isinstance(model, cls) else None

    def find_unique(self, cls: type, key: Key, value: object) -> object | None:
        """Return the primary key of the model with the unique key value."""
        return self._unique.get((cls, key, value))

    def is_absent(self, cls: type, key: Key, value: object) -> bool:
        """Whether ``get()`` found no model by the value of a unique key.

        Such values are not requested again until a model with the value
        is added or the map is cleared.
        """
        return (cls, key, value) in self._absent

    def add(
        self,
        cls: type,
        primary_key: object,
        model: object,
        unique: Sequence[tuple[Key, object]] = (),
    ) -> None:
        """Store a model unless another instance is stored for its key.

        `unique` are values of its unique keys, see `Mapper.unique_values`.
        """
        self._models.setdefault((cls, primary_key), model)
        for key, value in unique:
            self._unique.setdefault((cls, key, value), primary_key)
            self._absent.discard((cls, key, value))

    def add_absent(self, cls: type, key: Key, value: object) -> None:
        """Remember that no model has the value of the unique key."""
        if (cls, key, value) not in self._unique:
            self._absent.add((cls, key, value))

    def find_collection(
        self,
        cls: type,
        key: Key,
        value: object,
    ) -> tuple[object, ...] | None:
        """Return primary keys of all models with the key value."""
        return self._collections.get((cls, key, value))

    def add_collection(
        self,
        cls: type,
        key: Key,
        value: object,
        primary_keys: Sequence[object],
    ) -> None:
        self._collections[cls, key, value] = tuple(primary_keys)

    def clear(self) -> None:
        self._models.clear()
        self._unique.clear()
        self._absent.clear()
        self._collections.clear()
