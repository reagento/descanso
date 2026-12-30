"""Arguments of calls of client methods."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from inspect import Parameter, Signature, signature

from descanso.orm.core.errors import (
    DuplicateArgumentError,
    UnknownArgumentError,
    VariadicArgumentsError,
)

BuildKwargs = Callable[..., Mapping[str, object]]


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


IMMUTABLE_TYPES = (str, bytes, int, float, bool, type(None))


def is_immutable(value: object) -> bool:
    """Whether the value is a plain value that cannot be changed.

    Subclasses of built-in types may have changing attributes.
    """
    if type(value) in (tuple, frozenset) and isinstance(value, Iterable):
        return all(is_immutable(item) for item in value)
    return type(value) in IMMUTABLE_TYPES


class CallBuilder:
    """Arguments of a source turned into arguments of its method.

    Without `build_kwargs` arguments of the source are arguments of the
    method. Otherwise the source takes arguments of `build_kwargs`:
    arguments named like parameters of the method are passed to it
    directly, `build_kwargs` gets arguments named in its parameters and
    the other ones through ``**kwargs``. It returns other keyword
    arguments of the method.
    """

    def __init__(
        self,
        name: str,
        method: CallSignature,
        build_kwargs: BuildKwargs | None = None,
    ) -> None:
        """`name` is the name of the source in errors."""
        self._name = name
        self._method = method
        self._build_kwargs = build_kwargs
        self.inputs = (
            method if build_kwargs is None
            else CallSignature(signature(build_kwargs))
        )

    @property
    def is_static(self) -> bool:
        """Whether equal arguments always give equal calls of the method.

        `build_kwargs` may use other data and mutable defaults may change,
        so results of such calls are not reused between operations.
        """
        return self._build_kwargs is None and all(
            is_immutable(value) for value in self._method.defaults().values()
        )

    def renamed(self, name: str) -> "CallBuilder":
        return CallBuilder(name, self._method, self._build_kwargs)

    def call(
        self,
        arguments: Mapping[str, object],
    ) -> tuple[list[object], dict[str, object]]:
        """Return positional and keyword arguments of the method."""
        if self._build_kwargs is None:
            direct = {
                name: value
                for name, value in arguments.items()
                if self._method.accepts(name)
            }
            built: Mapping[str, object] = {}
        else:
            direct = {
                name: value
                for name, value in arguments.items()
                if name in self._method.names
            }
            built = self._build(self._build_kwargs, arguments, direct)
        self._check(arguments, direct, built)
        return self._method.split(
            {**self._method.defaults(), **direct, **built},
        )

    def _build(
        self,
        build_kwargs: BuildKwargs,
        arguments: Mapping[str, object],
        direct: Mapping[str, object],
    ) -> Mapping[str, object]:
        """Call `build_kwargs` with arguments it accepts."""
        args, kwargs = self.inputs.split({
            name: value
            for name, value in arguments.items()
            if name in self.inputs.names
            or (self.inputs.any_keyword and name not in direct)
        })
        return build_kwargs(*args, **kwargs)

    def _check(
        self,
        arguments: Mapping[str, object],
        direct: Mapping[str, object],
        built: Mapping[str, object],
    ) -> None:
        for name in arguments:
            if name not in direct and not self.inputs.accepts(name):
                raise UnknownArgumentError(self._name, name)
        for name in built:
            if name in direct:
                raise DuplicateArgumentError(self._name, name)
            if not self._method.accepts(name):
                raise UnknownArgumentError(self._name, name)
