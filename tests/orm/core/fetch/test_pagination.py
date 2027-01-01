"""Arguments of next pages."""

import pytest

from descanso.orm import (
    CursorPagination,
    EmptyPageError,
    NonPositiveLimitError,
    OffsetPagination,
    ResponsePathError,
    field,
)

PAGES = OffsetPagination(limit=2, total=field.meta.total)


def page() -> dict[str, object]:
    """Response with 5 items in the selection."""
    return {"meta": {"total": 5}}


def test_first_page():
    assert PAGES.first_params() == {"offset": 0, "limit": 2}


def test_offset_grows_by_received_models():
    # the server returned one model instead of two
    params = PAGES.next_params(page(), {"offset": 2, "limit": 2}, received=1)

    assert params == {"offset": 3}


def test_last_page():
    assert PAGES.next_params(page(), {"offset": 4, "limit": 2}, 1) is None


def test_empty_page_before_total():
    with pytest.raises(EmptyPageError):
        PAGES.next_params(page(), {"offset": 2, "limit": 2}, received=0)


def test_missing_total():
    with pytest.raises(ResponsePathError) as error:
        PAGES.next_params({"meta": {}}, {"offset": 0, "limit": 2}, 1)

    assert error.value.step == "total"


def test_non_positive_limit():
    with pytest.raises(NonPositiveLimitError):
        OffsetPagination(limit=0, total=field.total)


def test_cursor():
    pages = CursorPagination(field.next)

    assert pages.first_params() == {}
    assert pages.next_params({"next": "abc"}, {}, 1) == {"cursor": "abc"}
    assert pages.next_params({"next": None}, {"cursor": "abc"}, 1) is None
