"""Keys of related models waiting to be fetched."""

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass

from descanso.orm.core.declare.mapping import Mapper
from descanso.orm.core.errors import LoadingOrderError, LoadingOrderProblem


@dataclass(frozen=True)
class FetchRequest:
    """Fetching models of the mapper by values of its loader key."""

    mapper: Mapper
    key: str
    values: Sequence[object]


class FetchQueue:
    """Keys of related models to fetch, grouped by levels of the graph.

    Keys added while a level is fetched form the next level. It starts after
    all requests of the current level are done.
    """

    def __init__(self) -> None:
        self._next: dict[tuple[Mapper, str], dict[object, None]] = {}
        self._current: list[FetchRequest] = []
        self._pending: list[FetchRequest] = []

    def add(self, mapper: Mapper, key: str, values: Iterable[object]) -> None:
        self._next.setdefault((mapper, key), {}).update(dict.fromkeys(values))

    def next_request(
        self,
        is_known: Callable[[Mapper, str, object], bool],
    ) -> FetchRequest | None:
        """Return the next request or None if all keys are fetched.

        Values known by `is_known` at the moment of a request are skipped.
        """
        while self._current or self._next:
            if not self._current:
                self._start_next_level()
                continue
            candidate = self._current.pop(0)
            mapper, key = candidate.mapper, candidate.key
            unknown = [
                value for value in candidate.values
                if not is_known(mapper, key, value)
            ]
            if unknown:
                request = FetchRequest(mapper, key, unknown)
                self._pending.append(request)
                return request
        self._check_done()
        return None

    def check_pending(self, request: FetchRequest) -> None:
        if request not in self._pending:
            raise LoadingOrderError(LoadingOrderProblem.NOT_PENDING, request)

    def done(self, request: FetchRequest) -> None:
        self._pending.remove(request)

    def is_empty(self) -> bool:
        return not (self._current or self._next or self._pending)

    def _start_next_level(self) -> None:
        self._check_done()
        self._current = [
            FetchRequest(mapper, key, list(values))
            for (mapper, key), values in self._next.items()
        ]
        self._next = {}

    def _check_done(self) -> None:
        if self._pending:
            raise LoadingOrderError(
                LoadingOrderProblem.LEVEL_NOT_ACCEPTED,
                self._pending,
            )
