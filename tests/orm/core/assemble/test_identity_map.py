"""Models kept between operations of a session."""

from descanso.orm import IdentityMap
from ...models import Tag, User


def test_first_model_is_kept():
    identity_map = IdentityMap()
    first = User(1, "first")
    identity_map.add(User, 1, first)
    identity_map.add(User, 1, User(1, "second"))

    assert identity_map.find(User, 1) is first


def test_models_are_found_by_class():
    identity_map = IdentityMap()
    identity_map.add(User, 1, User(1, "user"))

    assert identity_map.find(Tag, 1) is None


def test_clear():
    identity_map = IdentityMap()
    identity_map.add(User, 1, User(1, "user"))
    identity_map.add_collection(User, "email", "a@test", [1])

    identity_map.clear()

    assert identity_map.find(User, 1) is None
    assert identity_map.find_collection(User, "email", "a@test") is None
