"""Recipes of Adaptix for models mapped by a registry.

Models are created by clients before their relationships are loaded, so
fields of relationships are skipped when data is loaded or dumped and their
required constructor parameters get placeholders.
"""

from collections.abc import Mapping
from functools import partial
from inspect import Parameter, Signature, signature
from typing import get_type_hints

from adaptix import Omitted, Provider, constructor, name_mapping

from descanso.orm.core.declare.registry import Registry


def constructor_hints(model: type) -> dict[str, object]:
    """Return resolved annotations of parameters of the model constructor.

    Annotations of `__init__` and `__new__` are preferred to annotations
    of fields.
    """
    hints = get_type_hints(model, include_extras=True)
    if model.__new__ is not object.__new__:
        hints.update(get_type_hints(model.__new__, include_extras=True))
    init = next(
        vars(base)["__init__"]
        for base in model.__mro__
        if "__init__" in vars(base)
    )
    if init is not object.__init__:
        hints.update(get_type_hints(init, include_extras=True))
    return hints


def placeholder_constructor(
    model: type,
    placeholders: Mapping[str, object],
) -> partial[object]:
    """Return the constructor passing placeholders to some parameters.

    It has the signature of the model without these parameters, with
    resolved annotations, so Adaptix loads other fields by their types.
    Parameters following a placeholder become keyword-only.
    """
    hints = constructor_hints(model)
    result = partial(model, **placeholders)
    parameters = [
        parameter.replace(
            annotation=hints.get(parameter.name, parameter.annotation),
        )
        for parameter in signature(result).parameters.values()
        if parameter.name not in placeholders
    ]
    result.__signature__ = Signature(  # type: ignore[attr-defined]
        parameters,
        return_annotation=model,
    )
    result.__annotations__ = {  # type: ignore[attr-defined]
        parameter.name: parameter.annotation for parameter in parameters
    } | {"return": model}
    return result


def orm_recipe(registry: Registry) -> list[Provider]:
    """Return providers skipping fields of relationships of the registry.

    Only direct fields are handled, paths like ``metadata.author`` need
    a recipe of their own. Defaults and factories of models are kept,
    fields excluded from the constructor are not passed to it. Skipped
    fields are not dumped either.
    """
    providers: list[Provider] = []
    for mapper in registry.mappers():
        fields = [path for path in mapper.properties if "." not in path]
        if not fields:
            continue
        parameters = signature(mapper.cls).parameters
        placeholders = {
            name: Omitted()
            for name in fields
            if name in parameters
            and parameters[name].default is Parameter.empty
        }
        if placeholders:
            providers.append(
                constructor(
                    mapper.cls,
                    placeholder_constructor(mapper.cls, placeholders),
                ),
            )
        providers.append(name_mapping(mapper.cls, skip=fields))
    return providers
