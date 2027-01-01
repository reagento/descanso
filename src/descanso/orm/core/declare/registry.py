from collections.abc import Iterable, Mapping, Sequence

from descanso.orm.core._key import Key, is_valid_key
from descanso.orm.core.declare._bound import (
    BoundRelationship,
    bind_relationship,
)
from descanso.orm.core.declare.mapping import Mapper, Relationship
from descanso.orm.core.errors import (
    AlreadyMappedError,
    KeyDeclarationError,
    NotConfiguredError,
    RelationshipCycleError,
    UnmappedTargetError,
)


class Registry:
    """Collection of mappers shared by sessions.

    Declare all mappers with `map_imperatively()` and call `configure()`
    once before creating sessions.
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
        properties: Mapping[str, Relationship] | None = None,
        primary_key: str = "id",
        unique_keys: Sequence[Key] = (),
    ) -> Mapper:
        """Map a model without changing its class.

        `properties` are keyed by dot separated paths of attributes
        receiving related models. `unique_keys` are other keys finding one
        model: a field name or a tuple of names of a composite key.
        """
        if cls in self._mappers:
            raise AlreadyMappedError(cls)
        if isinstance(unique_keys, str):
            raise KeyDeclarationError(cls, unique_keys)
        declared: set[frozenset[str]] = set()
        for key in unique_keys:
            fields = frozenset((key,) if isinstance(key, str) else key)
            if not is_valid_key(key) or fields in declared:
                raise KeyDeclarationError(cls, key)
            declared.add(fields)
        mapper = Mapper(
            cls,
            primary_key=primary_key,
            unique_keys=unique_keys,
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

    def mappers(self) -> list[Mapper]:
        return list(self._mappers.values())

    def mapper_for(self, tp: object) -> Mapper | None:
        self._configured()
        if not isinstance(tp, type):
            return None
        return self._mappers.get(tp)

    def relationships(self, mapper: Mapper) -> tuple[BoundRelationship, ...]:
        return self._configured()[mapper]

    def reachable(
        self,
        models: Iterable[type],
    ) -> list[tuple[Mapper, BoundRelationship]]:
        """Return relationships of the models and of their related models.

        Every relationship is paired with the mapper owning it.
        """
        configured = self._configured()
        pending = [self._mappers[model] for model in models]
        seen: set[Mapper] = set()
        found: list[tuple[Mapper, BoundRelationship]] = []
        while pending:
            mapper = pending.pop()
            if mapper in seen:
                continue
            seen.add(mapper)
            found.extend((mapper, item) for item in configured[mapper])
            pending.extend(item.target for item in configured[mapper])
        return found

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
