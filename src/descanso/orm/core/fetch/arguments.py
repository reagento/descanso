"""Arguments of calls of client methods."""

from collections.abc import Mapping, Sequence
from inspect import Parameter, Signature

from descanso.orm.core.errors import VariadicArgumentsError


class CallSignature:
    """Signature of a client method without the client parameter.

    Arguments are bound by name, positional-only ones are passed by
    position when the method is called.
    """

    def __init__(self, signature: Signature) -> None:
        parameters = list(signature.parameters.values())
        self.names = frozenset(signature.parameters)
        self._positional_only = [
            parameter.name
            for parameter in parameters
            if parameter.kind is Parameter.POSITIONAL_ONLY
        ]
        self._signature = signature.replace(parameters=[
            parameter.replace(kind=Parameter.POSITIONAL_OR_KEYWORD)
            if parameter.kind is Parameter.POSITIONAL_ONLY
            else parameter
            for parameter in parameters
        ])

    def bind(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> dict[str, object]:
        """Return all arguments of a call by name, defaults included.

        Variadic positional arguments are not supported.
        """
        bound = self._signature.bind_partial(*args, **kwargs)
        bound.apply_defaults()
        result: dict[str, object] = {}
        for name, value in bound.arguments.items():
            kind = self._signature.parameters[name].kind
            if kind is Parameter.VAR_POSITIONAL and value:
                raise VariadicArgumentsError(name)
            if kind is Parameter.VAR_KEYWORD and isinstance(value, dict):
                result.update(value)
            elif kind is not Parameter.VAR_POSITIONAL:
                result[name] = value
        return result

    def split(
        self,
        arguments: Mapping[str, object],
    ) -> tuple[list[object], dict[str, object]]:
        """Split bound arguments into positional and keyword ones."""
        positional = [arguments[name] for name in self._positional_only]
        keywords = {
            name: value
            for name, value in arguments.items()
            if name not in self._positional_only
        }
        return positional, keywords
