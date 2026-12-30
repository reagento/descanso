"""Changes of an identity map made by one operation."""

from collections.abc import Sequence
from typing import TypeVar

from descanso.orm.core.assemble.identity_map import IdentityMap

_T = TypeVar("_T")


class PendingChanges:
    """New models and collections found during a single operation.

    Reads see both stored and new data. `commit()` stores new models and
    collections in the identity map after the operation succeeds.
    """

    def __init__(self, identity_map: IdentityMap) -> None:
        self._identity_map = identity_map
        self._models: dict[tuple[type, object], object] = {}
        self._collections: dict[tuple[type, str, object], list[object]] = {}

    def add(self, cls: type, primary_key: object, model: object) -> bool:
        """Store a new model, return False if a model with the key is known.

        The first model with a key is kept.
        """
        if self.has_model(cls, primary_key):
            return False
        self._models[cls, primary_key] = model
        return True

    def has_model(self, cls: type, primary_key: object) -> bool:
        return (
            (cls, primary_key) in self._models
            or self._identity_map.find(cls, primary_key) is not None
        )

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
        key: str,
        values: Sequence[object],
        members: Sequence[tuple[object, object]],
    ) -> None:
        """Store complete collections of models by values of the key.

        `members` are pairs of a key value and a primary key of a model.
        """
        for value in values:
            self._collections[cls, key, value] = []
        for value, primary_key in members:
            collection = self._collections.get((cls, key, value))
            if collection is not None:
                collection.append(primary_key)

    def collection(
        self,
        cls: type,
        key: str,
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
            self._identity_map.add(cls, primary_key, model)
        for (cls, key, value), primary_keys in self._collections.items():
            if self._can_commit_collection(cls, key, value, primary_keys):
                self._identity_map.add_collection(
                    cls, key, value, primary_keys,
                )

    def _can_commit_collection(
        self,
        cls: type,
        key: str,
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
