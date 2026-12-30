"""Models in responses of a method and pages of a selection."""

from inspect import signature

import pytest

from descanso.orm import (
    NonPositiveLimitError,
    OffsetPagination,
    RepeatedPageError,
    ResponsePathError,
    UnexpectedValueError,
    field,
)
from descanso.orm.core.fetch.arguments import CallSignature
from descanso.orm.core.fetch.pagination import Pagination
from descanso.orm.core.fetch.source import PageReader, SourceSpec
from ...models import Tag, TagList, TagsResponse


def get_tags(ids: list[int], cursor: str = "") -> object:
    """Method of a client without the client parameter."""


def spec(
    path: tuple[str, ...] = (),
    pagination: Pagination | None = None,
    batch_size: int | None = None,
) -> SourceSpec[Tag]:
    return SourceSpec(
        name="tags",
        model=Tag,
        signature=CallSignature(signature(get_tags)),
        path=path,
        batch_size=batch_size,
        pagination=pagination,
    )


NESTED = tuple(field.data.tags)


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


def test_key_batches():
    batches = spec(batch_size=2).key_batches("ids", [3, 1, 3, 2])

    assert batches == [{"ids": [3, 1]}, {"ids": [2]}]


def test_non_positive_batch_size():
    with pytest.raises(NonPositiveLimitError):
        spec(batch_size=0)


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


def test_pagination_error_names_source():
    pages = spec(pagination=OffsetPagination(limit=1, total=field.total))
    reader = PageReader(pages, {"ids": [1]}, paginate=True)
    reader.next_call()

    with pytest.raises(ResponsePathError) as error:
        reader.accept([Tag(1, "a")])

    assert (error.value.source, error.value.step) == ("tags", "total")


def test_pagination_type_error_names_source():
    total = field.meta.total
    pages = spec(
        tuple(field.items),
        pagination=OffsetPagination(limit=1, total=total),
    )
    reader = PageReader(pages, {"ids": [1]}, paginate=True)
    reader.next_call()

    with pytest.raises(UnexpectedValueError) as error:
        reader.accept({"items": [Tag(1, "a")], "meta": {"total": "3"}})

    assert (error.value.source, error.value.path) == ("tags", tuple(total))


def test_repeated_page():
    endless = spec(pagination=Endless())
    reader = PageReader(endless, {"ids": [1]}, paginate=True)
    reader.next_call()
    reader.accept([])

    with pytest.raises(RepeatedPageError):
        reader.next_call()


def test_single_page_without_pagination():
    reader = PageReader(spec(), {"ids": [1]}, paginate=True)

    assert reader.next_call() == ([], {"ids": [1]})
    reader.accept([])
    assert reader.next_call() is None
