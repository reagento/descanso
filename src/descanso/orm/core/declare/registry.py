from collections.abc import Mapping, Sequence

from descanso.orm.core.declare._bound import (
    BoundRelationship,
    bind_relationship,
)
from descanso.orm.core.declare.mapping import Mapper, Relationship
from descanso.orm.core.errors import (
    AlreadyMappedError,
    NotConfiguredError,
    RelationshipCycleError,
    UnmappedTargetError,
)
from descanso.orm.core.fetch.loader import Loader


class Registry:
    """Collection of mappers shared by clients.

    Declare all mappers with `map_imperatively()` and call `configure()`
    once before using clients.
    """

    def __init__(self) -> None:
        self._mappers: dict[type, Mapper] = {}
        self._relationships: (
            dict[Mapper, tuple[BoundRelationship, ...]] | None
        ) = None

    def map_imperatively(
        self,
        cls: type,
        *,
        loaders: Mapping[str, Loader] | None = None,
        properties: Mapping[str, Relationship] | None = None,
        primary_key: str = "id",
    ) -> Mapper:
        """Map a model without changing it.

        `loaders` are keyed by the response field used to request and match
        models, `properties` are keyed by dot separated paths where related
        models are written before passing data to the model loader.
        """
        if cls in self._mappers:
            raise AlreadyMappedError(cls)
        mapper = Mapper(
            cls,
            primary_key=primary_key,
            loaders=dict(loaders or {}),
            properties=dict(properties or {}),
        )
        self._mappers[cls] = mapper
        self._relationships = None
        return mapper

    def configure(self) -> None:
        """Evaluate relationship conditions and validate the mapping."""
        relationships = {
            mapper: tuple(self._bind_relationships(mapper))
            for mapper in self._mappers.values()
        }
        _check_cycles(relationships)
        self._relationships = relationships

    def mapper_for(self, tp: object) -> Mapper | None:
        self._configured()
        if not isinstance(tp, type):
            return None
        return self._mappers.get(tp)

    def relationships(self, mapper: Mapper) -> tuple[BoundRelationship, ...]:
        return self._configured()[mapper]

    def _configured(self) -> dict[Mapper, tuple[BoundRelationship, ...]]:
        if self._relationships is None:
            raise NotConfiguredError
        return self._relationships

    def _bind_relationships(self, mapper: Mapper) -> list[BoundRelationship]:
        bound = []
        for field, relationship in mapper.properties.items():
            target = self._mappers.get(relationship.argument)
            if target is None:
                raise UnmappedTargetError(
                    mapper.cls,
                    field,
                    relationship.argument,
                    relationship.primaryjoin.remote.field_path(),
                )
            bound.append(
                bind_relationship(field, mapper, target, relationship),
            )
        return bound


def _check_cycles(
    relationships: Mapping[Mapper, Sequence[BoundRelationship]],
) -> None:
    finished: set[Mapper] = set()
    for mapper in relationships:
        _visit(mapper, relationships, [], finished)


def _visit(
    mapper: Mapper,
    relationships: Mapping[Mapper, Sequence[BoundRelationship]],
    path: list[Mapper],
    finished: set[Mapper],
) -> None:
    if mapper in finished:
        return
    if mapper in path:
        cycle = [*path[path.index(mapper):], mapper]
        raise RelationshipCycleError([item.cls for item in cycle])
    path.append(mapper)
    for relationship in relationships[mapper]:
        _visit(relationship.target, relationships, path, finished)
    path.pop()
    finished.add(mapper)
