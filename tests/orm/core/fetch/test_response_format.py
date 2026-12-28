"""Extracting records from responses and following pages."""

from collections.abc import Mapping

import pytest

from descanso.orm import (
    Collection,
    IncompletePageError,
    OffsetPagination,
    PreparedMethod,
    ResponseFormat,
    ResponsePage,
    field,
    loader,
)
from descanso.orm.core.fetch.loader import PageReader
from ...database import Database
from ...rows import make_user
from ...store import Decoded, Store

ALL_ARTICLES = loader(
    Store.get_article_page,
    result=OffsetPagination(limit=2, items=field.results, total=field.count),
)


class GroupUsers(ResponseFormat):
    """Pages of user groups addressed by group offset, items are users."""

    def __init__(self, limit: int) -> None:
        self._limit = limit

    def first_params(self) -> Mapping[str, object]:
        return {"offset": 0, "limit": self._limit}

    def extract(
        self,
        response: object,
        params: Mapping[str, object],
    ) -> ResponsePage:
        assert isinstance(response, dict)
        offset = params["offset"]
        assert isinstance(offset, int)
        groups = response["groups"]
        offset += len(groups)
        users = [user for collection in groups for user in collection["users"]]
        next_params = {"offset": offset, "limit": self._limit}
        has_next = offset < response["total"]
        return ResponsePage(users, next_params if has_next else None)


def read_ids(reader: PageReader, method: PreparedMethod) -> list[object]:
    """Read all pages, return primary keys of records."""
    while (call := reader.next_call()) is not None:
        args, kwargs = call
        response = method.prepare(*args, **kwargs)
        assert isinstance(response, Decoded)
        reader.accept(response)
    return [record.data["id"] for record in reader.records]


def test_nested_collection(store: Store):
    tags = loader(Store.get_tags, "ids", result=Collection(field.data.tags))
    [reader] = tags.readers_for_keys([1, 3])

    assert read_ids(reader, store.get_tags) == [1, 3]


def test_all_pages(store: Store, db: Database):
    reader = PageReader(ALL_ARTICLES, {})

    assert read_ids(reader, store.get_article_page) == [1, 2, 3]
    assert db.calls["articles/page"] == 2


def test_page_shorter_than_total(store: Store, db: Database):
    db.overstated_total = 1
    reader = PageReader(ALL_ARTICLES, {})

    with pytest.raises(IncompletePageError):
        read_ids(reader, store.get_article_page)


def test_offset_in_server_units(store: Store, db: Database):
    # 3 groups with 2 users each, 2 groups per page
    db.groups = [
        [make_user(1), make_user(2)],
        [make_user(3), make_user(4)],
        [make_user(5), make_user(6)],
    ]
    groups = loader(Store.get_groups, result=GroupUsers(limit=2))

    users = read_ids(PageReader(groups, {}), store.get_groups)

    assert users == [1, 2, 3, 4, 5, 6]
    assert db.calls == {"groups": 2}
