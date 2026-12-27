from collections.abc import Iterable, Mapping, Sequence

from .execution import Steps
from .factory import ModelFactory
from .identity_map import IdentityMap
from .mapping import Mapper
from .raw import RawObject, as_object
from .registry import Registry
from .shapes import MappedRaw, Shape

_EntityKey = tuple[type, object]
_GroupKey = tuple[type, str, object]
_Requests = dict[tuple[Mapper, str], dict[object, None]]


class GraphLoading:
    """Loading of relationships for a single client call.

    Fetches related data level by level for all models of the level at once,
    then creates models. The identity map is updated only after success.
    """

    def __init__(
        self,
        registry: Registry,
        identity_map: IdentityMap,
        factory: ModelFactory,
    ) -> None:
        self._registry = registry
        self._identity_map = identity_map
        self._factory = factory
        self._fetched: dict[_EntityKey, RawObject] = {}
        self._groups: dict[_GroupKey, list[object]] = {}
        self._built: dict[_EntityKey, object] = {}

    def resolve(self, raw: object, shape: Shape) -> Steps[object]:
        yield from self._fetch(shape.entities(raw))
        result = shape.assemble(raw, self)
        self._publish()
        return result

    def build(self, mapper: Mapper, raw: RawObject) -> object:
        identity = (mapper.cls, mapper.identity(raw))
        known = self._known_entity(*identity)
        if known is not None:
            return known
        related = {
            join.field: join.resolve(raw, self._find_related)
            for join in self._registry.joins(mapper)
        }
        entity = self._factory.create(mapper.cls, raw, related)
        self._built[identity] = entity
        return entity

    def create(
        self,
        tp: object,
        raw: object,
        related: Mapping[str, object],
    ) -> object:
        return self._factory.create(tp, raw, related)

    def _fetch(self, roots: Iterable[MappedRaw]) -> Steps[None]:
        level = self._remember_entities(roots)
        while level:
            requests = self._collect_requests(level)
            level = []
            for (mapper, key), values in requests.items():
                keys = [
                    value for value in values
                    if not self._is_known(mapper, key, value)
                ]
                if not keys:
                    continue
                items = yield from mapper.loaders[key].fetch(keys)
                entities = [(mapper, as_object(item)) for item in items]
                self._remember_groups(mapper, key, keys, entities)
                level.extend(self._remember_entities(entities))

    def _remember_entities(
        self,
        entities: Iterable[MappedRaw],
    ) -> list[MappedRaw]:
        """Store raw data of new models and return them."""
        new = []
        for mapper, raw in entities:
            identity = (mapper.cls, mapper.identity(raw))
            if identity in self._fetched or self._is_cached(*identity):
                continue
            self._fetched[identity] = raw
            new.append((mapper, raw))
        return new

    def _remember_groups(
        self,
        mapper: Mapper,
        key: str,
        values: Sequence[object],
        entities: Sequence[MappedRaw],
    ) -> None:
        if key == mapper.primary_key:
            return
        for value in values:
            self._groups[mapper.cls, key, value] = []
        for _, raw in entities:
            group = self._groups.get((mapper.cls, key, raw[key]))
            if group is not None:
                group.append(mapper.identity(raw))

    def _collect_requests(self, level: Iterable[MappedRaw]) -> _Requests:
        requests: _Requests = {}
        for mapper, raw in level:
            for join in self._registry.joins(mapper):
                request = (join.target, join.target_key)
                values = requests.setdefault(request, {})
                values.update(dict.fromkeys(join.keys(raw)))
        return requests

    def _is_known(self, mapper: Mapper, key: str, value: object) -> bool:
        if key == mapper.primary_key:
            return (
                (mapper.cls, value) in self._fetched
                or self._is_cached(mapper.cls, value)
            )
        return (
            (mapper.cls, key, value) in self._groups
            or self._identity_map.find_group(mapper.cls, key, value)
            is not None
        )

    def _is_cached(self, cls: type, primary_key: object) -> bool:
        return self._identity_map.find(cls, primary_key) is not None

    def _find_related(
        self,
        mapper: Mapper,
        key: str,
        value: object,
    ) -> Sequence[object]:
        if key == mapper.primary_key:
            primary_keys: Sequence[object] = (value,)
        else:
            primary_keys = self._group(mapper.cls, key, value)
        return [
            entity
            for primary_key in primary_keys
            if (entity := self._entity(mapper, primary_key)) is not None
        ]

    def _group(self, cls: type, key: str, value: object) -> Sequence[object]:
        group = self._groups.get((cls, key, value))
        if group is not None:
            return group
        return self._identity_map.find_group(cls, key, value) or ()

    def _entity(self, mapper: Mapper, primary_key: object) -> object | None:
        known = self._known_entity(mapper.cls, primary_key)
        if known is not None:
            return known
        raw = self._fetched.get((mapper.cls, primary_key))
        return None if raw is None else self.build(mapper, raw)

    def _known_entity(self, cls: type, primary_key: object) -> object | None:
        built = self._built.get((cls, primary_key))
        if built is not None:
            return built
        return self._identity_map.find(cls, primary_key)

    def _publish(self) -> None:
        for (cls, primary_key), entity in self._built.items():
            self._identity_map.add(cls, primary_key, entity)
        for (cls, key, value), primary_keys in self._groups.items():
            if self._can_publish_group(cls, key, value, primary_keys):
                self._identity_map.add_group(cls, key, value, primary_keys)

    def _can_publish_group(
        self,
        cls: type,
        key: str,
        value: object,
        primary_keys: Sequence[object],
    ) -> bool:
        """Concurrent calls may have cached the group or its members."""
        if self._identity_map.find_group(cls, key, value) is not None:
            return False
        return all(self._is_cached(cls, pk) for pk in primary_keys)
