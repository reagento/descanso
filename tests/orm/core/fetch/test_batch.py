"""Records of other clients and creation of their models."""

import pytest

from descanso.orm import Batch, UnexpectedDataError
from ...models import Tag, User
from ...store import creator

ROWS = [{"id": 1, "name": "user1"}]


def test_record_of_other_model():
    batch = Batch(User, ROWS, creator(User))

    with pytest.raises(UnexpectedDataError):
        batch.complete_record(ROWS[0], Tag)
