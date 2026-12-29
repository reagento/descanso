"""Contracts of client methods usable by sessions.

A method returns a prepared response: decoded data and a way to create
models from records of these data after their relationships are loaded.
Methods of Descanso clients and methods decorated with `many` support it.
"""

from collections.abc import Awaitable, Callable, Mapping
from inspect import Signature
from typing import Protocol, TypeVar, runtime_checkable

_T = TypeVar("_T")
_ResultT_co = TypeVar("_ResultT_co", covariant=True)


class PreparedResponse(Protocol[_ResultT_co]):
    """Decoded response of a client method with postponed model creation."""

    @property
    def data(self) -> object:
        """Decoded data containing records of models."""
        raise NotImplementedError

    @property
    def result_type(self) -> object:
        """Type of the complete result, such as `list[User]`."""
        raise NotImplementedError

    def complete(self) -> _ResultT_co:
        """Create the result without loading relationships."""
        raise NotImplementedError

    def can_complete_record(self, model: type) -> bool:
        """Check if `complete_record()` can create models of the class.

        It is checked before related models are requested.
        """
        raise NotImplementedError

    def complete_record(
        self,
        data: Mapping[str, object],
        model: type[_T],
    ) -> _T:
        """Create a model from a record with ready related models.

        Related models must be kept as is, the record may contain fields
        which are not fields of the model.
        """
        raise NotImplementedError


@runtime_checkable
class PreparedMethod(Protocol):
    """Method of a client instance usable by sync sessions."""

    @property
    def prepare(self) -> Callable[..., PreparedResponse[object]]:
        """Request data with arguments of the method."""
        raise NotImplementedError


@runtime_checkable
class AsyncPreparedMethod(Protocol):
    """Method of a client instance usable by async sessions."""

    @property
    def prepare_async(
        self,
    ) -> Callable[..., Awaitable[PreparedResponse[object]]]:
        """Request data with arguments of the method."""
        raise NotImplementedError


@runtime_checkable
class MethodDescriptor(Protocol):
    """Method descriptor of a client class."""

    @property
    def signature(self) -> Signature:
        """Signature including the client parameter.

        Positional-only parameters are accepted by name.
        """
        raise NotImplementedError
