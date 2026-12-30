from collections.abc import Mapping
from dataclasses import dataclass

from descanso.orm.core._access import is_missing, read
from descanso.orm.core.declare.paths import JoinCondition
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
    """External mapping of a model: its primary key and relationships."""

    def __init__(
        self,
        cls: type,
        *,
        primary_key: str,
        properties: Mapping[str, Relationship],
    ) -> None:
        self.cls = cls
        self.primary_key = primary_key
        self.properties = properties

    def identity(self, model: object) -> object:
        return self.value(model, self.primary_key)

    def value(self, model: object, key: str) -> object:
        """Return the non-null value of the key of the model."""
        value = read(model, key)
        if value is None or is_missing(value):
            raise MissingFieldError(self.cls, key)
        return value

    def __repr__(self) -> str:
        return f"Mapper({self.cls.__name__})"
