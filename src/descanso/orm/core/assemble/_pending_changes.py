"""Changes of an identity map made by one operation."""

from collections.abc import Mapping, Sequence
from typing import TypeVar

from descanso.orm.core._key import Key
from descanso.orm.core.assemble.identity_map import IdentityMap, UniqueValue
from descanso.orm.core.errors import UniqueKeyConflictError

_T = TypeVar("_T")


class PendingChanges:
    """New models, their unique keys and collections of one operation.

    Reads see both stored and new data. `commit()` stores them in the
    identity map after the operation succeeds.
    """

    def __init__(self, identity_map: IdentityMap) -> None:
        self._identity_map = identity_map
        self._models: dict[tuple[type, object], object] = {}
        self._unique_values: dict[
            tuple[type, object],
            Sequence[tuple[Key, object]],
        ] = {}
        self._unique: dict[UniqueValue, object] = {}
        self._collections: dict[
            tuple[type, Key, object],
            Sequence[object],
        ] = {}

    def add(
        self,
        cls: type,
        primary_key: object,
        model: object,
        unique: Sequence[tuple[Key, object]] = (),
    ) -> None:
        """Store a new model and values of its unique keys.

        Fails if another model has a value of its unique key.
        """
        for key, value in unique:
            known = self.find_unique(cls, key, value)
            if known is not None and known != primary_key:
                raise UniqueKeyConflictError(
                    cls, key, value, [known, primary_key],
                )
        self._models[cls, primary_key] = model
        self._unique_values[cls, primary_key] = unique
        for key, value in unique:
            self._unique[cls, key, value] = primary_key

    def has_model(self, cls: type, primary_key: object) -> bool:
        return (
            (cls, primary_key) in self._models
            or self._identity_map.find(cls, primary_key) is not None
        )

    def find_unique(self, cls: type, key: Key, value: object) -> object | None:
        """Return the primary key of the model with the unique key value."""
        primary_key = self._unique.get((cls, key, value))
        if primary_key is not None:
            return primary_key
        return self._identity_map.find_unique(cls, key, value)

    def find(self, cls: type[_T], primary_key: object) -> _T | None:
        """Return the stored model or the first new one with the key."""
        stored = self._identity_map.find(cls, primary_key)
        if stored is not None:
            return stored
        model = self._models.get((cls, primary_key))
        return model if isinstance(model, cls) else None

    def add_collections(
        self,
        cls: type,
        key: Key,
        collections: Mapping[object, Sequence[object]],
    ) -> None:
        """Store primary keys of all models by values of the key."""
        for value, primary_keys in collections.items():
            self._collections[cls, key, value] = primary_keys

    def collection(
        self,
        cls: type,
        key: Key,
        value: object,
    ) -> Sequence[object] | None:
        """Return primary keys of all models with the key value.

        Returns None if the collection is not loaded.
        """
        collection = self._collections.get((cls, key, value))
        if collection is not None:
            return collection
        return self._identity_map.find_collection(cls, key, value)

    def commit(self) -> None:
        for (cls, primary_key), model in self._models.items():
            unique = self._unique_values[cls, primary_key]
            self._identity_map.add(cls, primary_key, model, unique)
        for (cls, key, value), primary_keys in self._collections.items():
            if self._can_commit_collection(cls, key, value, primary_keys):
                self._identity_map.add_collection(
                    cls, key, value, primary_keys,
                )

    def _can_commit_collection(
        self,
        cls: type,
        key: Key,
        value: object,
        primary_keys: Sequence[object],
    ) -> bool:
        """Concurrent calls may have stored the collection or its models."""
        if self._identity_map.find_collection(cls, key, value) is not None:
            return False
        return all(
            self._identity_map.find(cls, primary_key) is not None
            for primary_key in primary_keys
        )
