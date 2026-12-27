from collections.abc import Mapping, Sequence

RawObject = Mapping[str, object]


def as_object(raw: object) -> RawObject:
    if not isinstance(raw, Mapping):
        message = f"Expected JSON object, got {type(raw).__name__}"
        raise TypeError(message)
    return raw


def as_list(raw: object) -> list[object]:
    if not isinstance(raw, list):
        message = f"Expected JSON array, got {type(raw).__name__}"
        raise TypeError(message)
    return raw


def value_at(raw: object, steps: Sequence[str]) -> object:
    for step in steps:
        raw = as_object(raw)[step]
    return raw
