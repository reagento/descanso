"""Arguments of calls of client methods."""

from collections.abc import Mapping, Sequence
from inspect import Parameter, Signature

from descanso.orm.core.errors import VariadicArgumentsError


class CallSignature:
    """Signature of a callable, a client method without the client.

    Arguments are bound by name, positional-only ones are passed by
    position when the method is called.
    """

    def __init__(self, signature: Signature) -> None:
        parameters = list(signature.parameters.values())
        self.names = frozenset(
            parameter.name
            for parameter in parameters
            if parameter.kind
            not in (Parameter.VAR_POSITIONAL, Parameter.VAR_KEYWORD)
        )
        self.any_keyword = any(
            parameter.kind is Parameter.VAR_KEYWORD
            for parameter in parameters
        )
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

    def accepts(self, name: str) -> bool:
        return name in self.names or self.any_keyword

    def bind(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> dict[str, object]:
        """Return passed arguments by name, without defaults.

        Variadic positional arguments are not supported.
        """
        bound = self._signature.bind_partial(*args, **kwargs)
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

    def defaults(self) -> dict[str, object]:
        return {
            parameter.name: parameter.default
            for parameter in self._signature.parameters.values()
            if parameter.default is not Parameter.empty
        }

    def split(
        self,
        arguments: Mapping[str, object],
    ) -> tuple[list[object], dict[str, object]]:
        """Split arguments into positional and keyword ones.

        Positional arguments end at the first missing one.
        """
        positional = []
        for name in self._positional_only:
            if name not in arguments:
                break
            positional.append(arguments[name])
        keywords = {
            name: value
            for name, value in arguments.items()
            if name not in self._positional_only[:len(positional)]
        }
        return positional, keywords
