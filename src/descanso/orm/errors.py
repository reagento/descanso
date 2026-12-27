class OrmError(Exception):
    """Base error of relationship loading."""


class ConfigurationError(OrmError):
    """Mappers describe an impossible or ambiguous loading scheme."""


class MissingRelatedError(OrmError):
    """Server did not return an entity referenced by a loaded object."""


class IncompletePageError(OrmError):
    """Pagination stopped before reaching the declared number of items."""
