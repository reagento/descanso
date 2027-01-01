"""Models and keys in responses of methods and pages of selections."""

from inspect import signature

import pytest

from descanso.orm import (
    GroupingError,
    OffsetPagination,
    RepeatedPageError,
    ResponsePathError,
    UnexpectedValueError,
    field,
)
from descanso.orm.core.declare.paths import FieldPath
from descanso.orm.core.fetch.arguments import CallSignature
from descanso.orm.core.fetch.pagination import Pagination
from descanso.orm.core.fetch.steps import PageReader, SelectSpec, SourceSpec
from ...models import Tag, TagList, TagsResponse


def get_tags(ids: list[int], offset: int = 0, limit: int = 10) -> object:
    """Method of a client without the client parameter."""


def spec(
    path: tuple[str, ...] = (),
    pagination: Pagination | None = None,
) -> SourceSpec[Tag]:
    return SourceSpec(
        name="tags",
        model=Tag,
        signature=CallSignature(signature(get_tags)),
        by={},
        pagination=pagination,
        path=path,
    )


def select_spec(
    keys: FieldPath,
    group_by: FieldPath | None = None,
) -> SelectSpec[Tag]:
    return SelectSpec(
        name="search",
        model=Tag,
        signature=CallSignature(signature(get_tags)),
        by={},
        pagination=None,
        keys=tuple(keys),
        group_by=None if group_by is None else tuple(group_by),
        resolve_by=None,
    )


NESTED = tuple(field.data.tags)
PAGES = OffsetPagination(limit=2, total=field.meta.total)


def response(*tags: Tag) -> TagsResponse:
    return TagsResponse(TagList(list(tags)))


def test_models_at_path():
    tag = Tag(1, "a")

    assert spec(NESTED).models(response(tag)) == [tag]


def test_single_model():
    tag = Tag(1, "a")

    assert spec().models(tag) == [tag]


def test_unexpected_model():
    with pytest.raises(UnexpectedValueError) as error:
        spec(NESTED).models(TagsResponse(TagList([TagList([])])))  # type: ignore[list-item]

    assert (error.value.source, error.value.path) == ("tags", NESTED)


def test_missing_path():
    with pytest.raises(ResponsePathError) as error:
        spec(("data", "users")).models(response())

    assert (error.value.source, error.value.step) == ("tags", "users")


def test_list_is_replaced_in_place():
    page = response(Tag(1, "copy"))
    tags = page.data.tags
    known = Tag(1, "known")

    result = spec(NESTED).with_models(page, [known])

    assert result is page
    assert page.data.tags is tags
    assert tags == [known]
    assert tags[0] is known


def test_single_model_is_replaced():
    known = Tag(1, "known")

    assert spec().with_models(Tag(1, "copy"), [known]) is known


@pytest.mark.parametrize(
    ("keys", "data"),
    [
        (field, [3, 1, 3]),
        (field.ids, {"ids": [3, 1, 3]}),
        (field.each().id, [{"id": 3}, {"id": 1}, {"id": 3}]),
    ],
    ids=["root", "field", "each"],
)
def test_found_keys(keys: FieldPath, data: object):
    assert select_spec(keys).found_keys(data) == [3, 1, 3]


def test_groups():
    hits = select_spec(field.each().id, group_by=field.each().parent)
    data = [{"id": 3, "parent": 1}, {"id": 4, "parent": 2}]

    assert hits.groups(data, "article_id") == [(1, 3), (2, 4)]


def test_groups_of_other_length():
    hits = select_spec(field.ids, group_by=field.parents)
    data = {"ids": [3, 4], "parents": [1]}

    with pytest.raises(GroupingError):
        hits.groups(data, "article_id")


def test_keys_are_not_array():
    with pytest.raises(UnexpectedValueError) as error:
        select_spec(field.ids).found_keys({"ids": 42})

    assert error.value.source == "search"


def test_groups_without_group_by():
    with pytest.raises(GroupingError) as error:
        select_spec(field).groups([1], "article_id")

    assert (error.value.source, error.value.key) == ("search", "article_id")


def test_missing_key_path():
    with pytest.raises(ResponsePathError) as error:
        select_spec(field.ids).found_keys({})

    assert (error.value.source, error.value.step) == ("search", "ids")


def test_first_call_uses_page_params():
    reader = PageReader(spec(pagination=PAGES), {"ids": [1]})

    assert reader.first_call() == ([], {"ids": [1], "offset": 0, "limit": 2})


def test_passed_params_win():
    reader = PageReader(spec(pagination=PAGES), {"ids": [1], "offset": 5})

    assert reader.next_call() == ([], {"ids": [1], "offset": 5, "limit": 2})


class Endless(Pagination):
    """Broken pagination requesting the same page."""

    def first_params(self) -> dict[str, object]:
        return {}

    def next_params(
        self,
        response: object,
        params: object,
        received: int,
    ) -> dict[str, object]:
        return {}


def test_pagination_counts_models():
    pages = spec(NESTED, pagination=PAGES)
    reader = PageReader(pages, {"ids": [1]})
    reader.next_call()
    page = {"data": {"tags": [Tag(1, "a")]}, "meta": {"total": 3}}

    reader.accept(page, 1)

    assert reader.next_call() == ([], {"ids": [1], "offset": 1, "limit": 2})


def test_pagination_error_names_source():
    pages = spec(pagination=OffsetPagination(limit=1, total=field.total))
    reader = PageReader(pages, {"ids": [1]})
    reader.next_call()

    with pytest.raises(ResponsePathError) as error:
        reader.accept([Tag(1, "a")], 1)

    assert (error.value.source, error.value.step) == ("tags", "total")


def test_pagination_type_error_names_source():
    total = field.meta.total
    pages = spec(
        tuple(field.items),
        pagination=OffsetPagination(limit=1, total=total),
    )
    reader = PageReader(pages, {"ids": [1]})
    reader.next_call()

    with pytest.raises(UnexpectedValueError) as error:
        reader.accept({"items": [Tag(1, "a")], "meta": {"total": "3"}}, 1)

    assert (error.value.source, error.value.path) == ("tags", tuple(total))


def test_repeated_page():
    endless = spec(pagination=Endless())
    reader = PageReader(endless, {"ids": [1]})
    reader.next_call()
    reader.accept([], 0)

    with pytest.raises(RepeatedPageError):
        reader.next_call()


def test_single_page_without_pagination():
    reader = PageReader(spec(), {"ids": [1]})

    assert reader.next_call() == ([], {"ids": [1], "offset": 0, "limit": 10})
    reader.accept([], 0)
    assert reader.next_call() is None
