from collections.abc import Sequence


class IdentityMap:
    """Models loaded by a client, reused between its calls.

    Keeps complete models by primary key and complete selections of models
    by other loader keys. Call `clear()` to load fresh data.
    """

    def __init__(self) -> None:
        self._entities: dict[tuple[type, object], object] = {}
        self._groups: dict[tuple[type, str, object], tuple[object, ...]] = {}

    def find(self, cls: type, primary_key: object) -> object | None:
        return self._entities.get((cls, primary_key))

    def add(self, cls: type, primary_key: object, entity: object) -> object:
        """Store a model and return the instance stored first for its key."""
        return self._entities.setdefault((cls, primary_key), entity)

    def find_group(
        self,
        cls: type,
        key: str,
        value: object,
    ) -> tuple[object, ...] | None:
        """Return primary keys of all models with the key value."""
        return self._groups.get((cls, key, value))

    def add_group(
        self,
        cls: type,
        key: str,
        value: object,
        primary_keys: Sequence[object],
    ) -> None:
        self._groups[cls, key, value] = tuple(primary_keys)

    def clear(self) -> None:
        self._entities.clear()
        self._groups.clear()
