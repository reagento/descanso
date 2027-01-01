"""Keys of related models waiting to be fetched."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from descanso.orm.core._key import Key
from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.errors import LoadingOrderError, LoadingOrderProblem


@dataclass(frozen=True)
class FetchRequest:
    """Fetching models of the mapper by values of its loader key."""

    mapper: Mapper
    key: Key
    values: Sequence[object]


class FetchQueue:
    """Keys of related models to fetch, grouped by levels of the graph.

    Keys added while a level is fetched form the next level. It starts after
    all requests of the current level are done.
    """

    def __init__(self) -> None:
        self._next: dict[tuple[Mapper, Key], dict[object, None]] = {}
        self._level: list[FetchRequest] = []
        self._pending: list[FetchRequest] = []

    def add(self, mapper: Mapper, key: Key, values: Iterable[object]) -> None:
        self._next.setdefault((mapper, key), {}).update(dict.fromkeys(values))

    def next_level(self) -> list[FetchRequest] | None:
        """Return candidates of requests of the next level.

        Returns None if there are no keys to fetch.
        """
        self._check_done()
        if not self._next:
            return None
        self._level = [
            FetchRequest(mapper, key, list(values))
            for (mapper, key), values in self._next.items()
        ]
        self._next = {}
        return list(self._level)

    def start(
        self,
        candidate: FetchRequest,
        is_known: Callable[[Mapper, Key, object], bool],
    ) -> FetchRequest | None:
        """Return the request of unknown values or None if all are known.

        Values known by `is_known` at the moment of the call are skipped.
        """
        if candidate not in self._level:
            raise LoadingOrderError(LoadingOrderProblem.NOT_PENDING, candidate)
        self._level.remove(candidate)
        unknown = [
            value for value in candidate.values
            if not is_known(candidate.mapper, candidate.key, value)
        ]
        if not unknown:
            return None
        request = FetchRequest(candidate.mapper, candidate.key, unknown)
        self._pending.append(request)
        return request

    def check_pending(self, request: FetchRequest) -> None:
        if request not in self._pending:
            raise LoadingOrderError(LoadingOrderProblem.NOT_PENDING, request)

    def done(self, request: FetchRequest) -> None:
        self._pending.remove(request)

    def is_empty(self) -> bool:
        return not (self._next or self._level or self._pending)

    def _check_done(self) -> None:
        if self._level or self._pending:
            raise LoadingOrderError(
                LoadingOrderProblem.LEVEL_NOT_ACCEPTED,
                self._level or self._pending,
            )
