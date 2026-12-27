from collections.abc import Mapping, Sequence

from .errors import ConfigurationError
from .mapping import Join, KeyLoader, Mapper, Relationship, make_join


class Registry:
    """Collection of mappers shared by clients.

    Declare all mappers with `map_imperatively()` and call `configure()`
    once before using clients.
    """

    def __init__(self) -> None:
        self._mappers: dict[type, Mapper] = {}
        self._joins: dict[Mapper, tuple[Join, ...]] | None = None

    def map_imperatively(
        self,
        cls: type,
        *,
        loaders: Mapping[str, KeyLoader] | None = None,
        properties: Mapping[str, Relationship] | None = None,
        primary_key: str = "id",
    ) -> Mapper:
        """Map a model without changing it.

        `loaders` are keyed by the response field used to request and match
        models, `properties` are keyed by the model field to fill.
        """
        if cls in self._mappers:
            message = f"{cls.__name__} is already mapped"
            raise ConfigurationError(message)
        mapper = Mapper(
            cls,
            primary_key=primary_key,
            loaders=dict(loaders or {}),
            properties=dict(properties or {}),
        )
        self._mappers[cls] = mapper
        self._joins = None
        return mapper

    def configure(self) -> None:
        """Evaluate relationship conditions and validate the mapping."""
        joins = {
            mapper: tuple(self._make_joins(mapper))
            for mapper in self._mappers.values()
        }
        _check_cycles(joins)
        self._joins = joins

    def mapper_for(self, tp: object) -> Mapper | None:
        self._configured()
        if not isinstance(tp, type):
            return None
        return self._mappers.get(tp)

    def joins(self, mapper: Mapper) -> tuple[Join, ...]:
        return self._configured()[mapper]

    def _configured(self) -> dict[Mapper, tuple[Join, ...]]:
        if self._joins is None:
            message = "Call registry.configure() first"
            raise ConfigurationError(message)
        return self._joins

    def _make_joins(self, mapper: Mapper) -> list[Join]:
        joins = []
        for field, rel in mapper.properties.items():
            target = self._mappers.get(rel.argument)
            if target is None:
                message = (
                    f"{mapper.cls.__name__}.{field}: "
                    f"{rel.argument.__name__} is not mapped"
                )
                raise ConfigurationError(message)
            joins.append(make_join(field, mapper, target, rel))
        return joins


registry = Registry


def _check_cycles(joins: Mapping[Mapper, Sequence[Join]]) -> None:
    finished: set[Mapper] = set()
    for mapper in joins:
        _visit(mapper, joins, [], finished)


def _visit(
    mapper: Mapper,
    joins: Mapping[Mapper, Sequence[Join]],
    path: list[Mapper],
    finished: set[Mapper],
) -> None:
    if mapper in finished:
        return
    if mapper in path:
        cycle = [*path[path.index(mapper):], mapper]
        message = (
            "Relationship cycle: "
            + " -> ".join(item.cls.__name__ for item in cycle)
        )
        raise ConfigurationError(message)
    path.append(mapper)
    for join in joins[mapper]:
        _visit(join.target, joins, path, finished)
    path.pop()
    finished.add(mapper)
