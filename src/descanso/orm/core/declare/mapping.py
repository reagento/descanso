from collections.abc import Mapping
from dataclasses import dataclass

from descanso.orm.core.declare.paths import JoinCondition
from descanso.orm.core.errors import MissingFieldError
from descanso.orm.core.fetch.loader import Loader


@dataclass(frozen=True)
class Relationship:
    """Related model and the condition to find it.

    Use it in mapper `properties`, keyed by a dot separated path where the
    value is written to the data passed to the model loader.
    `primaryjoin` is ``local.<path> == remote.<key>`` or
    ``remote.<key>.in_(local.<path>)``: `local` is a record of the model
    owning the relationship, `remote` is a loader key of `argument`.
    """

    argument: type
    primaryjoin: JoinCondition


class Mapper:
    """External mapping of a model: how to load it and its relationships."""

    def __init__(
        self,
        cls: type,
        *,
        primary_key: str,
        loaders: Mapping[str, Loader],
        properties: Mapping[str, Relationship],
    ) -> None:
        self.cls = cls
        self.primary_key = primary_key
        self.loaders = loaders
        self.properties = properties

    def identity(self, record: Mapping[str, object]) -> object:
        return self.value(record, self.primary_key)

    def value(self, record: Mapping[str, object], key: str) -> object:
        """Return the non-null value of the key in a record of the model."""
        value = record.get(key)
        if value is None:
            raise MissingFieldError(self.cls, key)
        return value

    def __repr__(self) -> str:
        return f"Mapper({self.cls.__name__})"
