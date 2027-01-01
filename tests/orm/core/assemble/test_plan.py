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
from descanso.orm.core.assemble._queue import FetchRequest
from ...mapping import retort
from ...models import Article, Comment, Tag, User
from ...rows import make_article, make_comment, make_tag, make_user

_T = TypeVar("_T")


def article(article_id: int, **row: object) -> Article:
    return retort.load({**make_article(article_id), **row}, Article)


def user(user_id: int) -> User:
    return retort.load(make_user(user_id), User)


def start_level(plan: LoadingPlan[Article]) -> list[FetchRequest]:
    """Start all candidates of the next level."""
    level = plan.next_level()
    assert level is not None
    return [
        request
        for candidate in level
        if (request := plan.start(candidate)) is not None
    ]


def requests_of_level(plan: LoadingPlan[Article]) -> dict[str, list[object]]:
    """Return values of requests of the level keyed by the model name."""
    return {
        request.mapper.cls.__name__: list(request.values)
        for request in start_level(plan)
    }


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
        plan.next_level()

    assert error.value.problem is LoadingOrderProblem.LEVEL_NOT_ACCEPTED


def test_result_waits_for_loading(plan: LoadingPlan[Article]):
    with pytest.raises(LoadingOrderError) as error:
        plan.result()

    assert error.value.problem is LoadingOrderProblem.NOT_COMPLETE


def test_duplicate_accept_is_rejected(plan: LoadingPlan[Article]):
    request = start_level(plan)[0]
    plan.accept(request, {}, [])

    with pytest.raises(LoadingOrderError) as error:
        plan.accept(request, {}, [])

    assert error.value.problem is LoadingOrderProblem.NOT_PENDING


def accept_level(
    plan: LoadingPlan[Article],
    models: dict[str, list[object]],
) -> None:
    for request in start_level(plan):
        name = request.mapper.cls.__name__
        new = plan.take(request.mapper, models.get(name, []))
        plan.accept(request, {}, new)
    assert plan.next_level() is None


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

    assert plan.next_level() is None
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
    for request in start_level(plan):
        name = request.mapper.cls.__name__
        if name == "Comment":
            new = plan.take(request.mapper, [comment])
            plan.accept(request, {2: [5]}, new)
        else:
            plan.accept(request, {}, plan.take(request.mapper, found[name]))
    assert start_level(plan) == []  # the author of the comment is known

    first, second = plan.result()

    assert first.comments == []
    assert second.comments == [comment]


def test_known_values_are_skipped_when_started(plan: LoadingPlan[Article]):
    level = plan.next_level()
    assert level is not None
    users = next(item for item in level if item.mapper.cls is User)
    plan.take(users.mapper, [user(1)])

    assert plan.start(users) is None


def test_level_waits_for_started_candidates(plan: LoadingPlan[Article]):
    plan.next_level()

    with pytest.raises(LoadingOrderError) as error:
        plan.next_level()

    assert error.value.problem is LoadingOrderProblem.LEVEL_NOT_ACCEPTED


@dataclass
class Person:
    id: int


@dataclass
class Admin(Person):
    pass


def test_one_instance_for_two_mappers():
    mappers = Registry()
    mappers.map_imperatively(Admin)
    mappers.map_imperatively(Person)
    mappers.configure()
    plan = LoadingPlan(mappers, IdentityMap(), Person)
    person_mapper, admin_mapper = (
        mappers.mapper_for(cls) for cls in (Person, Admin)
    )
    assert person_mapper is not None
    assert admin_mapper is not None
    admin = Admin(1)

    as_person = plan.take(person_mapper, [admin])
    as_admin = plan.take(admin_mapper, [admin])
    plan.include(person_mapper, as_person)
    plan.include(admin_mapper, as_admin)

    assert plan.model(admin_mapper, 1) is admin
    assert plan.model(person_mapper, 1) is admin
