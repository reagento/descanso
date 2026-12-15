import pytest

from descanso.api.call_arguments import CallArgumentsResolver


def get_item(
    item_id: int,
    /,
    locale: str = "en",
    *,
    limit: int,
    offset: int = 0,
) -> None: ...


def list_items(
    category: str,
    *tags: str,
    sort: str = "asc",
    **filters: int,
) -> None: ...


def test_argument_order_with_defaults() -> None:
    resolver = CallArgumentsResolver.from_callable(get_item)
    arguments = resolver.resolve((42,), {"offset": 5, "limit": 10})

    assert list(arguments.items()) == [
        ("item_id", 42),
        ("offset", 5),
        ("limit", 10),
        ("locale", "en"),
    ]


def test_positional_only_parameter_by_name() -> None:
    resolver = CallArgumentsResolver.from_callable(get_item)
    arguments = resolver.resolve(
        (),
        {"item_id": 42, "limit": 10, "locale": "fr"},
    )

    assert arguments == {
        "item_id": 42,
        "locale": "fr",
        "limit": 10,
        "offset": 0,
    }


@pytest.mark.parametrize(
    ("args", "kwargs", "error"),
    [
        ((42,), {}, "limit"),
        ((42, "en", 10), {}, "positional"),
        ((42, "en", 10, 0), {}, "positional"),
        ((42,), {"item_id": 43, "limit": 10}, "item_id"),
        ((42, "en"), {"locale": "fr", "limit": 10}, "locale"),
        ((42,), {"count": 10}, "limit"),
        ((42,), {"limit": 10, "unknown": 1}, "unknown"),
    ],
)
def test_invalid_arguments(
    args: tuple[object, ...],
    kwargs: dict[str, object],
    error: str,
) -> None:
    resolver = CallArgumentsResolver.from_callable(get_item)
    with pytest.raises(TypeError, match=error):
        resolver.resolve(args, kwargs)


def test_variadic_arguments() -> None:
    resolver = CallArgumentsResolver.from_callable(list_items)
    arguments = resolver.resolve(("pens", "office", "sale"), {"price": 5})

    assert list(arguments.items()) == [
        ("category", "pens"),
        ("tags", ("office", "sale")),
        ("filters", {"price": 5}),
        ("sort", "asc"),
    ]
    assert resolver.resolve(("pens",), {}) == {
        "category": "pens",
        "tags": (),
        "sort": "asc",
        "filters": {},
    }
