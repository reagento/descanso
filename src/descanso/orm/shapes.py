"""Location of mapped models inside a method result type."""

from collections.abc import Mapping, Sequence
from types import NoneType, UnionType
from typing import Protocol, Union, get_args, get_origin

from .mapping import Mapper
from .raw import RawObject, as_list, as_object
from .registry import Registry
from .type_hints import field_types

MappedRaw = tuple[Mapper, RawObject]


class Assembler(Protocol):
    def build(self, mapper: Mapper, raw: RawObject) -> object:
        """Return the mapped model with its relationships."""
        raise NotImplementedError

    def create(
        self,
        tp: object,
        raw: object,
        related: Mapping[str, object],
    ) -> object:
        """Create an unmapped dataclass containing mapped models."""
        raise NotImplementedError


class Shape(Protocol):
    def entities(self, raw: object) -> list[MappedRaw]:
        """Return raw data of all mapped models inside the result."""
        raise NotImplementedError

    def assemble(self, raw: object, assembler: Assembler) -> object:
        raise NotImplementedError


class EntityShape(Shape):
    def __init__(self, mapper: Mapper) -> None:
        self._mapper = mapper

    def entities(self, raw: object) -> list[MappedRaw]:
        return [(self._mapper, as_object(raw))]

    def assemble(self, raw: object, assembler: Assembler) -> object:
        return assembler.build(self._mapper, as_object(raw))


class ListShape(Shape):
    def __init__(self, item: Shape) -> None:
        self._item = item

    def entities(self, raw: object) -> list[MappedRaw]:
        return [
            entity
            for item in as_list(raw)
            for entity in self._item.entities(item)
        ]

    def assemble(self, raw: object, assembler: Assembler) -> object:
        return [self._item.assemble(item, assembler) for item in as_list(raw)]


class ContainerShape(Shape):
    """Dataclass, such as a page, with mapped models in some fields."""

    def __init__(self, tp: object, fields: Mapping[str, Shape]) -> None:
        self._tp = tp
        self._fields = fields

    def entities(self, raw: object) -> list[MappedRaw]:
        data = as_object(raw)
        return [
            entity
            for name, shape in self._fields.items()
            if name in data
            for entity in shape.entities(data[name])
        ]

    def assemble(self, raw: object, assembler: Assembler) -> object:
        data = as_object(raw)
        related = {
            name: shape.assemble(data[name], assembler)
            for name, shape in self._fields.items()
            if name in data
        }
        return assembler.create(self._tp, data, related)


class NullableShape(Shape):
    def __init__(self, item: Shape) -> None:
        self._item = item

    def entities(self, raw: object) -> list[MappedRaw]:
        return [] if raw is None else self._item.entities(raw)

    def assemble(self, raw: object, assembler: Assembler) -> object:
        return None if raw is None else self._item.assemble(raw, assembler)


_SEQUENCES: Sequence[object] = (list, Sequence)
_UNIONS: Sequence[object] = (Union, UnionType)


def shape_of(tp: object, registry: Registry) -> Shape | None:
    """Return the shape of a type or None if it has no mapped models."""
    return _ShapeDiscovery(registry).shape_of(tp, ())


class _ShapeDiscovery:
    def __init__(self, registry: Registry) -> None:
        self._registry = registry
        self._recursive: set[object] = set()

    def shape_of(
        self,
        tp: object,
        outer: tuple[object, ...],
    ) -> Shape | None:
        if tp in outer:
            self._recursive.update(outer[outer.index(tp):])
            return None
        mapper = self._registry.mapper_for(tp)
        if mapper is not None:
            return EntityShape(mapper)
        outer = (*outer, tp)
        origin = get_origin(tp)
        if origin in _SEQUENCES:
            return self._list_shape_of(get_args(tp), outer)
        if origin in _UNIONS:
            return self._nullable_shape_of(get_args(tp), outer)
        return self._container_shape_of(tp, outer)

    def _list_shape_of(
        self,
        arguments: Sequence[object],
        outer: tuple[object, ...],
    ) -> Shape | None:
        if not arguments:
            return None
        item = self.shape_of(arguments[0], outer)
        return None if item is None else ListShape(item)

    def _nullable_shape_of(
        self,
        variants: Sequence[object],
        outer: tuple[object, ...],
    ) -> Shape | None:
        """Support `X | None`, other unions are loaded as is."""
        if len(variants) != 2 or NoneType not in variants:  # noqa: PLR2004
            return None
        (item_type,) = (tp for tp in variants if tp is not NoneType)
        item = self.shape_of(item_type, outer)
        return None if item is None else NullableShape(item)

    def _container_shape_of(
        self,
        tp: object,
        outer: tuple[object, ...],
    ) -> Shape | None:
        types = field_types(tp)
        if types is None:
            return None
        fields = {
            name: shape
            for name, hint in types.items()
            if (shape := self.shape_of(hint, outer)) is not None
        }
        if not fields:
            return None
        if tp in self._recursive:
            message = f"Recursive {tp} with mapped models is not supported"
            raise TypeError(message)
        return ContainerShape(tp, fields)
