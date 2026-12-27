from collections.abc import Mapping
from typing import get_origin

from descanso.client import Loader
from .raw import as_object
from .type_hints import field_types


class ModelFactory:
    """Creates models from raw data and already created related models.

    Only dataclasses are supported. Raw field names must match model fields.
    """

    def __init__(self, loader: Loader) -> None:
        self._loader = loader

    def create(
        self,
        tp: object,
        raw: object,
        related: Mapping[str, object],
    ) -> object:
        types = field_types(tp)
        if types is None:
            message = f"{tp} is not a dataclass"
            raise TypeError(message)
        data = as_object(raw)
        arguments = {
            name: (
                related[name] if name in related
                else self._loader.load(data[name], hint)
            )
            for name, hint in types.items()
            if name in related or name in data
        }
        return _origin(tp)(**arguments)


def _origin(tp: object) -> type:
    origin = get_origin(tp) or tp
    if not isinstance(origin, type):
        message = f"{tp} is not a class"
        raise TypeError(message)
    return origin
