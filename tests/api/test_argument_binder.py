import pytest

from descanso.api.argument_binder import ArgumentBinder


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
    binder = ArgumentBinder.from_callable(get_item)
    arguments = binder.bind((42,), {"offset": 5, "limit": 10})

    assert list(arguments.items()) == [
        ("item_id", 42),
        ("offset", 5),
        ("limit", 10),
        ("locale", "en"),
    ]


def test_positional_only_parameter_by_name() -> None:
    binder = ArgumentBinder.from_callable(get_item)
    arguments = binder.bind((), {"item_id": 42, "limit": 10, "locale": "fr"})

    assert arguments == {
        "item_id": 42,
        "locale": "fr",
        "limit": 10,
        "offset": 0,
    }


@pytest.mark.parametrize(
    ("args", "kwargs"),
    [
        ((42,), {}),
        ((42, "en", 10), {}),
        ((42,), {"item_id": 43, "limit": 10}),
        ((42,), {"count": 10}),
        ((42,), {"limit": 10, "unknown": 1}),
    ],
)
def test_invalid_arguments(
    args: tuple[object, ...],
    kwargs: dict[str, object],
) -> None:
    binder = ArgumentBinder.from_callable(get_item)
    with pytest.raises(TypeError):
        binder.bind(args, kwargs)


def test_variadic_arguments() -> None:
    binder = ArgumentBinder.from_callable(list_items)
    arguments = binder.bind(("pens", "office", "sale"), {"price": 5})

    assert list(arguments.items()) == [
        ("category", "pens"),
        ("tags", ("office", "sale")),
        ("filters", {"price": 5}),
        ("sort", "asc"),
    ]
    assert binder.bind(("pens",), {}) == {
        "category": "pens",
        "tags": (),
        "sort": "asc",
        "filters": {},
    }
