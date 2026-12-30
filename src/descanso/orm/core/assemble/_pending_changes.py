"""Changes of an identity map made by one operation."""

from collections.abc import Mapping, Sequence
from typing import TypeVar

from descanso.orm.core.assemble.identity_map import IdentityMap

_T = TypeVar("_T")


class PendingChanges:
    """New models, collections and keys found during a single operation.

    Reads see both stored and new data. `commit()` stores them in the
    identity map after the operation succeeds.
    """

    def __init__(self, identity_map: IdentityMap) -> None:
        self._identity_map = identity_map
        self._models: dict[tuple[type, object], object] = {}
        self._collections: dict[
            tuple[type, str, object],
            Sequence[object],
        ] = {}
        self._transitions: dict[
            tuple[tuple[str, str], object],
            Sequence[object],
        ] = {}
        self._local: set[tuple[tuple[str, str], object]] = set()
        self._local_collections: set[tuple[type, str, object]] = set()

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
        collections: Mapping[object, Sequence[object]],
        *,
        shared: bool,
    ) -> None:
        """Store primary keys of all models by values of the key.

        Only `shared` collections are committed.
        """
        for value, primary_keys in collections.items():
            self._collections[cls, key, value] = primary_keys
            if not shared:
                self._local_collections.add((cls, key, value))

    def transition(
        self,
        select: tuple[str, str],
        value: object,
    ) -> Sequence[object] | None:
        """Return keys found by a select for a value of a key.

        `select` is the name of the select and of the key.
        """
        keys = self._transitions.get((select, value))
        if keys is not None:
            return keys
        return self._identity_map.find_transition(select, value)

    def add_transitions(
        self,
        select: tuple[str, str],
        transitions: Mapping[object, Sequence[object]],
        *,
        shared: bool,
    ) -> None:
        """Store transitions, only `shared` ones are committed."""
        for value, keys in transitions.items():
            self._transitions[select, value] = keys
            if not shared:
                self._local.add((select, value))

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
            if (cls, key, value) in self._local_collections:
                continue
            if self._can_commit_collection(cls, key, value, primary_keys):
                self._identity_map.add_collection(
                    cls, key, value, primary_keys,
                )
        for (select, value), keys in self._transitions.items():
            if (select, value) not in self._local:
                self._identity_map.add_transition(select, value, keys)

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
