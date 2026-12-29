"""Loading of related models in the style of SQLAlchemy imperative mapping.

`descanso.orm.core` contains relationship logic independent of Descanso:
`declare` describes models and relationships, `fetch` gets records from
clients, `assemble` builds models and caches them, `resolver` runs it.
`descanso.orm.session` binds mappers to client instances.
"""

__all__ = [
    "AlreadyMappedError",
    "AsyncLoadRelationships",
    "AsyncMethodError",
    "AsyncPreparedMethod",
    "AsyncSession",
    "Batch",
    "ClientNotFoundError",
    "Collection",
    "ConditionError",
    "ConfigurationError",
    "DataError",
    "EmptyPageError",
    "FieldPath",
    "IdentityMap",
    "IncompletePageError",
    "KeyArgumentError",
    "LoadRelationships",
    "Loader",
    "LoadingOrderError",
    "LoadingOrderProblem",
    "Mapper",
    "MethodDescriptor",
    "MissingFieldError",
    "MissingLoaderError",
    "MissingRelatedError",
    "NestedTargetKeyError",
    "NonPositiveLimitError",
    "NotConfiguredError",
    "OffsetPagination",
    "OrmError",
    "PreparedMethod",
    "PreparedResponse",
    "PrimaryKeyLoaderError",
    "Registry",
    "Relationship",
    "RelationshipCycleError",
    "RelationshipError",
    "RepeatedPageError",
    "ResponseFormat",
    "ResponsePage",
    "Session",
    "SyncMethodError",
    "UnexpectedDataError",
    "UnmappedTargetError",
    "UnmappedTypeError",
    "UnsupportedMethodError",
    "UnsupportedModelError",
    "VariadicArgumentsError",
    "field",
    "loader",
    "local",
    "many",
    "remote",
]

from .core.assemble.identity_map import IdentityMap
from .core.declare.mapping import Mapper, Relationship
from .core.declare.paths import FieldPath, field, local, remote
from .core.declare.registry import Registry
from .core.errors import (
    AlreadyMappedError,
    AsyncMethodError,
    ClientNotFoundError,
    ConditionError,
    ConfigurationError,
    DataError,
    EmptyPageError,
    IncompletePageError,
    KeyArgumentError,
    LoadingOrderError,
    LoadingOrderProblem,
    MissingFieldError,
    MissingLoaderError,
    MissingRelatedError,
    NestedTargetKeyError,
    NonPositiveLimitError,
    NotConfiguredError,
    OrmError,
    PrimaryKeyLoaderError,
    RelationshipCycleError,
    RelationshipError,
    RepeatedPageError,
    SyncMethodError,
    UnexpectedDataError,
    UnmappedTargetError,
    UnmappedTypeError,
    UnsupportedMethodError,
    UnsupportedModelError,
    VariadicArgumentsError,
)
from .core.fetch.batch import Batch
from .core.fetch.loader import Loader, loader
from .core.fetch.many import many
from .core.fetch.prepared import (
    AsyncPreparedMethod,
    MethodDescriptor,
    PreparedMethod,
    PreparedResponse,
)
from .core.fetch.response_format import (
    Collection,
    OffsetPagination,
    ResponseFormat,
    ResponsePage,
)
from .core.resolver import AsyncLoadRelationships, LoadRelationships
from .session import AsyncSession, Session
