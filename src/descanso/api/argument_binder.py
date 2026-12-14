from collections.abc import Callable
from dataclasses import dataclass
from inspect import Parameter, Signature


def _call_signature(func: Callable[..., object]) -> Signature:
    signature = Signature.from_callable(func, follow_wrapped=False)
    # Keep accepting positional-only arguments by name, as getcallargs did.
    parameters = [
        param.replace(kind=Parameter.POSITIONAL_OR_KEYWORD)
        if param.kind == Parameter.POSITIONAL_ONLY
        else param
        for param in signature.parameters.values()
    ]
    return signature.replace(parameters=parameters)


@dataclass(frozen=True, slots=True)
class ArgumentBinder:
    signature: Signature
    parameter_names: frozenset[str]
    positional_names: tuple[str, ...]
    variadic_names: tuple[str, ...]
    defaults: tuple[tuple[str, object], ...]

    @classmethod
    def from_callable(cls, func: Callable[..., object]) -> "ArgumentBinder":
        signature = _call_signature(func)
        parameters = signature.parameters.values()
        variadic_kinds = (Parameter.VAR_POSITIONAL, Parameter.VAR_KEYWORD)
        return cls(
            signature=signature,
            parameter_names=frozenset(signature.parameters),
            positional_names=tuple(
                param.name
                for param in parameters
                if param.kind == Parameter.POSITIONAL_OR_KEYWORD
            ),
            variadic_names=tuple(
                param.name
                for param in parameters
                if param.kind in variadic_kinds
            ),
            defaults=tuple(
                (param.name, param.default)
                for param in parameters
                if param.default is not Parameter.empty
            ),
        )

    def bind(
        self,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> dict[str, object]:
        if self.variadic_names or len(args) > len(self.positional_names):
            return self._bind_with_signature(args, kwargs)

        arguments = dict(zip(self.positional_names, args, strict=False))
        if not kwargs and len(args) == len(self.parameter_names):
            return arguments

        arguments.update(kwargs)
        # A duplicate positional and keyword argument overwrites one entry.
        if len(arguments) == len(args) + len(kwargs):
            for name, default in self.defaults:
                arguments.setdefault(name, default)
            if arguments.keys() == self.parameter_names:
                return arguments

        # Let Signature.bind report invalid calls with its usual TypeError.
        return self._bind_with_signature(args, kwargs)

    def _bind_with_signature(
        self,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> dict[str, object]:
        bound = self.signature.bind(*args, **kwargs)
        bound.apply_defaults()
        # Preserve invocation order for transformers that iterate arguments.
        provided_names = (
            *self.positional_names[: len(args)],
            *self.variadic_names,
            *kwargs,
        )
        arguments = {
            name: bound.arguments[name]
            for name in provided_names
            if name in bound.arguments
        }
        arguments.update(bound.arguments)
        return arguments
