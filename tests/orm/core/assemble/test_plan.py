"""Protocol of a loading plan and setting of relationships."""

from dataclasses import dataclass
from typing import TypeVar

import pytest
from adaptix import Omitted

from descanso.orm import (
    IdentityMap,
    LoadingOrderError,
    LoadingOrderProblem,
    MissingFieldError,
    MissingRelatedError,
    Registry,
)
from descanso.orm.core.assemble._plan import LoadingPlan
from ...mapping import retort
from ...models import Article, Comment, Tag, User
from ...rows import make_article, make_comment, make_tag, make_user

_T = TypeVar("_T")


def article(article_id: int, **row: object) -> Article:
    return retort.load({**make_article(article_id), **row}, Article)


def user(user_id: int) -> User:
    return retort.load(make_user(user_id), User)


def requests_of_level(plan: LoadingPlan[Article]) -> dict[str, list[object]]:
    """Return values of requests of the level keyed by the model name."""
    requests = {}
    while (request := plan.next_request()) is not None:
        requests[request.mapper.cls.__name__] = list(request.values)
        if len(requests) == 3:  # users, tags, comments
            break
    return requests


def make_plan(
    mappers: Registry,
    identity_map: IdentityMap,
    model: type[_T],
    roots: list[_T],
) -> LoadingPlan[_T]:
    plan = LoadingPlan(mappers, identity_map, model)
    plan.add_roots(roots)
    return plan


@pytest.fixture
def plan(mappers: Registry) -> LoadingPlan[Article]:
    roots = [article(1, author_id=1, tag_ids=[3]), article(2, author_id=1)]
    return make_plan(mappers, IdentityMap(), Article, roots)


def test_keys_of_level(plan: LoadingPlan[Article]):
    assert requests_of_level(plan) == {
        "User": [1],
        "Tag": [3],
        "Comment": [1, 2],
    }


def test_next_level_waits_for_accept(plan: LoadingPlan[Article]):
    requests_of_level(plan)

    with pytest.raises(LoadingOrderError) as error:
        plan.next_request()

    assert error.value.problem is LoadingOrderProblem.LEVEL_NOT_ACCEPTED


def test_result_waits_for_loading(plan: LoadingPlan[Article]):
    with pytest.raises(LoadingOrderError) as error:
        plan.result()

    assert error.value.problem is LoadingOrderProblem.NOT_COMPLETE


def test_duplicate_accept_is_rejected(plan: LoadingPlan[Article]):
    request = plan.next_request()
    assert request is not None
    plan.accept(request, {})

    with pytest.raises(LoadingOrderError) as error:
        plan.accept(request, {})

    assert error.value.problem is LoadingOrderProblem.NOT_PENDING


def accept_level(
    plan: LoadingPlan[Article],
    models: dict[str, list[object]],
) -> None:
    while (request := plan.next_request()) is not None:
        plan.take(request.mapper, models.get(request.mapper.cls.__name__, []))
        plan.accept(request, {})


def test_result_sets_relationships(plan: LoadingPlan[Article]):
    tag = retort.load(make_tag(3), Tag)
    accept_level(plan, {"User": [user(1)], "Tag": [tag]})

    first, second = plan.result()

    assert first.author is second.author
    assert first.tags == [Tag(3, "tag3")]
    assert second.comments == []


def test_missing_related_sets_nothing(mappers: Registry):
    roots = [article(1, author_id=1)]
    plan = make_plan(mappers, IdentityMap(), Article, roots)
    accept_level(plan, {})

    with pytest.raises(MissingRelatedError) as error:
        plan.result()

    assert (error.value.model, error.value.value) == (User, 1)
    assert isinstance(roots[0].comments, Omitted)


def test_known_model_is_returned(mappers: Registry):
    identity_map = IdentityMap()
    known = user(1)
    identity_map.add(User, 1, known)
    plan = make_plan(mappers, identity_map, User, [user(1)])

    assert plan.next_request() is None
    assert plan.result() == [known]
    assert plan.result()[0] is known


@dataclass
class Draft:
    id: int | None


def test_model_without_primary_key():
    mappers = Registry()
    mappers.map_imperatively(Draft)
    mappers.configure()

    with pytest.raises(MissingFieldError) as error:
        make_plan(mappers, IdentityMap(), Draft, [Draft(None)])

    assert (error.value.model, error.value.field) == (Draft, "id")


def test_unloaded_collection(plan: LoadingPlan[Article], mappers: Registry):
    comments = mappers.mapper_for(Comment)
    assert comments is not None

    with pytest.raises(LoadingOrderError) as error:
        plan.collection(comments, "parent_id", 1)

    assert error.value.problem is LoadingOrderProblem.COLLECTION_NOT_LOADED


def test_collections_are_given(plan: LoadingPlan[Article]):
    comment = retort.load(make_comment(5, 2, 1), Comment)
    found: dict[str, list[object]] = {
        "User": [user(1)],
        "Tag": [retort.load(make_tag(3), Tag)],
    }
    while (request := plan.next_request()) is not None:
        name = request.mapper.cls.__name__
        if name == "Comment":
            plan.take(request.mapper, [comment])
            plan.accept(request, {2: [5]})
        else:
            plan.take(request.mapper, found[name])
            plan.accept(request, {})

    first, second = plan.result()

    assert first.comments == []
    assert second.comments == [comment]
