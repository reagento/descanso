"""Keys of models: a field name or a tuple of names of a composite key."""

Key = str | tuple[str, ...]


def key_name(key: Key) -> str:
    """Return the key for messages, such as ``(tenant_id, username)``."""
    if isinstance(key, str):
        return key
    return f"({', '.join(key)})"


def is_valid_key(key: Key) -> bool:
    """Whether a composite key has two or more different fields."""
    if isinstance(key, str):
        return True
    return len(key) >= 2 and len(set(key)) == len(key)  # noqa: PLR2004
