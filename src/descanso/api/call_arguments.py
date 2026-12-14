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
class CallArgumentsResolver:
    signature: Signature
    parameter_names: frozenset[str]
    positional_names: tuple[str, ...]
    variadic_names: tuple[str, ...]
    defaults: tuple[tuple[str, object], ...]

    @classmethod
    def from_callable(
        cls,
        func: Callable[..., object],
    ) -> "CallArgumentsResolver":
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

    def resolve(
        self,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> dict[str, object]:
        if self.variadic_names:
            return self._resolve_variadic(args, kwargs)

        arguments = self._resolve_positional(args, kwargs)
        if not kwargs and len(args) == len(self.parameter_names):
            return arguments

        arguments.update(kwargs)
        for name, default in self.defaults:
            arguments.setdefault(name, default)
        if arguments.keys() != self.parameter_names:
            self._check_names(arguments)
        return arguments

    def _resolve_positional(
        self,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> dict[str, object]:
        arguments: dict[str, object] = {}
        for index, value in enumerate(args):
            if index >= len(self.positional_names):
                message = "too many positional arguments"
                raise TypeError(message)
            name = self.positional_names[index]
            if name in kwargs:
                message = f"multiple values for argument {name!r}"
                raise TypeError(message)
            arguments[name] = value
        return arguments

    def _check_names(self, arguments: dict[str, object]) -> None:
        for param in self.signature.parameters.values():
            if param.name in arguments:
                continue
            kind = (
                "keyword-only " if param.kind == Parameter.KEYWORD_ONLY else ""
            )
            message = f"missing a required {kind}argument: {param.name!r}"
            raise TypeError(message)
        for name in arguments:
            if name not in self.parameter_names:
                message = f"got an unexpected keyword argument {name!r}"
                raise TypeError(message)

    def _resolve_variadic(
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
