from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from descanso.orm.core._access import is_missing, read
from descanso.orm.core._key import Key
from descanso.orm.core.declare.paths import JoinCondition, key_value
from descanso.orm.core.errors import MissingFieldError


@dataclass(frozen=True)
class Relationship:
    """Related model and the condition to find it.

    Use it in mapper `properties`, keyed by a dot separated path of the
    attribute receiving related models. `primaryjoin` is
    ``local.<path> == remote.<key>`` or ``remote.<key>.in_(local.<path>)``:
    `local` is the model owning the relationship, `remote` is `argument`.
    """

    argument: type
    primaryjoin: JoinCondition


class Mapper:
    """External mapping of a model: its keys and relationships.

    `primary_key` identifies a model, every one of `unique_keys` finds at
    most one model too.
    """

    def __init__(
        self,
        cls: type,
        *,
        primary_key: str,
        unique_keys: Sequence[Key] = (),
        properties: Mapping[str, Relationship],
    ) -> None:
        self.cls = cls
        self.primary_key = primary_key
        self.unique_keys = tuple(unique_keys)
        self.properties = properties

    def identity(self, model: object) -> object:
        value = read(model, self.primary_key)
        if value is None or is_missing(value):
            raise MissingFieldError(self.cls, self.primary_key)
        return value

    def is_unique(self, key: Key) -> bool:
        """Whether a value of the key finds at most one model."""
        return key == self.primary_key or key in self.unique_keys

    def unique_values(self, model: object) -> list[tuple[Key, object]]:
        """Return values of unique keys of the model.

        A key with a None field is skipped, a missing field is an error.
        """
        return [
            (key, value)
            for key in self.unique_keys
            if (value := self.unique_value(model, key)) is not None
        ]

    def unique_value(self, model: object, key: Key) -> object | None:
        """Return the value of a unique key, None if a field is None.

        A value of a composite key is a tuple, a missing field is an error.
        """
        names = key if isinstance(key, tuple) else (key,)
        values = [read(model, name) for name in names]
        for name, value in zip(names, values, strict=True):
            if is_missing(value):
                raise MissingFieldError(self.cls, name)
        if any(value is None for value in values):
            return None
        if isinstance(key, tuple):
            return key_value(values, key)
        return values[0]

    def __repr__(self) -> str:
        return f"Mapper({self.cls.__name__})"
