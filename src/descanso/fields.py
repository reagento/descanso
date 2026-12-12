from abc import abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import Enum, unique
from typing import (
    Any,
    Protocol,
    runtime_checkable,
)

from .method_spec import MethodSpec

EXTRA_BODY_TYPE = "body_type"
EXTRA_RESPONSE_TYPE = "response_type"


@unique
class FieldDestination(Enum):
    URL = "url"
    HEADER = "headers"
    BODY = "body"
    FILE = "files"
    QUERY = "query_params"
    EXTRA = "extras"
    RESPONSE = "response"
    UNDEFINED = "undefined"


@dataclass
class FieldIn:
    name: str
    type_hint: Any
    consumed_by: list["Transformer"] = field(default_factory=list)


@dataclass
class FieldOut:
    name: str | None
    dest: FieldDestination
    type_hint: Any


@runtime_checkable
class Transformer(Protocol):
    @abstractmethod
    def transform_fields(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
    ) -> Sequence[FieldOut]:
        """Return only the fields this transformer declares."""
        raise NotImplementedError
