from collections.abc import Sequence
from dataclasses import fields, is_dataclass
from types import NoneType, UnionType
from typing import (
    Protocol,
    TypeVar,
    Union,
    get_args,
    get_origin,
    get_type_hints,
    runtime_checkable,
)

from .errors import ConfigurationError


@runtime_checkable
class _Subscriptable(Protocol):
    def __getitem__(self, arguments: tuple[object, ...]) -> object:
        raise NotImplementedError


def field_types(tp: object) -> dict[str, object] | None:
    """Return init field types of a dataclass with type vars substituted.

    Returns None if `tp` is neither a dataclass nor its parametrization.
    """
    origin = get_origin(tp) or tp
    if not isinstance(origin, type) or not is_dataclass(origin):
        return None
    hints = get_type_hints(origin)
    substitution = dict(
        zip(getattr(origin, "__parameters__", ()), get_args(tp), strict=False),
    )
    return {
        field.name: _substitute(hints[field.name], substitution)
        for field in fields(origin)
        if field.init
    }


def _substitute(hint: object, substitution: dict[object, object]) -> object:
    if isinstance(hint, TypeVar):
        return substitution.get(hint, hint)
    parameters = getattr(hint, "__parameters__", ())
    if not parameters or not isinstance(hint, _Subscriptable):
        return hint
    return hint[tuple(substitution.get(param, param) for param in parameters)]


def type_at(tp: object, steps: Sequence[str]) -> object:
    """Return the type of a nested dataclass field."""
    for step in steps:
        types = field_types(_without_none(tp))
        if types is None or step not in types:
            message = f"Cannot find field {step!r} in {tp}"
            raise ConfigurationError(message)
        tp = types[step]
    return tp


def _without_none(tp: object) -> object:
    """Return `X` for `X | None`, other types as is."""
    variants = [arg for arg in get_args(tp) if arg is not NoneType]
    if get_origin(tp) in (Union, UnionType) and len(variants) == 1:
        return variants[0]
    return tp
