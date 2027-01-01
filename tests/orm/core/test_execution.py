"""Calls of loadings one by one and concurrently."""

import asyncio
import contextlib
import threading
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from inspect import signature
from typing import TypeVar

import pytest

from descanso.orm import AsyncioExecutor, NonPositiveLimitError
from descanso.orm.core.execution import (
    AsyncRunner,
    Call,
    Loading,
    gather,
    run,
    run_async,
    run_concurrently,
    run_concurrently_async,
)
from descanso.orm.core.fetch.arguments import CallSignature
from descanso.orm.core.fetch.steps import SourceSpec

TIMEOUT = 5
_T = TypeVar("_T")


def method(value: int) -> None:
    """Method of a client without the client parameter."""


SPEC = SourceSpec(
    name="step",
    model=object,
    signature=CallSignature(signature(method)),
    by={},
    pagination=None,
    path=(),
)


class Step:
    """Method of a client calling `handle` with the value, calls are logged.

    Sync and async calls are counted to find the largest number of
    concurrent ones.
    """

    def __init__(self, handle: Callable[[int], int] = abs) -> None:
        self.spec = SPEC
        self.calls: list[int] = []
        self.active = 0
        self.most_active = 0
        self._handle = handle
        self._lock = threading.Lock()

    def call(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        value = self._start(args)
        try:
            return self._handle(value)
        finally:
            self._stop()

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        value = self._start(args)
        try:
            for _ in range(3):
                await asyncio.sleep(0)
            return self._handle(value)
        finally:
            self._stop()

    def _start(self, args: Sequence[object]) -> int:
        value = args[0]
        assert isinstance(value, int)
        with self._lock:
            self.calls.append(value)
            self.active += 1
            self.most_active = max(self.most_active, self.active)
        return value

    def _stop(self) -> None:
        with self._lock:
            self.active -= 1


def fetch(step: Step, value: int) -> Loading[object]:
    return (yield Call(step, [value], {}))


def fetch_all(step: Step, values: Sequence[int]) -> Loading[list[object]]:
    return (yield from gather([fetch(step, value) for value in values]))


def test_one_by_one():
    step = Step(lambda value: value * 10)

    assert run(fetch_all(step, [1, 2, 3])) == [10, 20, 30]
    assert step.calls == [1, 2, 3]
    assert step.most_active == 1


def test_nested_groups_with_one_worker():
    step = Step()
    loading = gather([fetch_all(step, [1, 2]), fetch_all(step, [3])])

    with ThreadPoolExecutor(max_workers=1) as executor:
        result = run_concurrently(loading, executor)

    assert result == [[1, 2], [3]]


class Pairs:
    """Handler letting calls pass only in pairs, so they must overlap."""

    def __init__(self) -> None:
        self._barrier = threading.Barrier(2, timeout=TIMEOUT)

    def __call__(self, value: int) -> int:
        self._barrier.wait()
        return value


def test_calls_overlap_up_to_limit():
    step = Step(Pairs())

    with ThreadPoolExecutor(max_workers=2) as executor:
        result = run_concurrently(fetch_all(step, [1, 2, 3, 4]), executor)

    assert result == [1, 2, 3, 4]
    assert step.most_active == 2


class SecondFirst:
    """Handler returning the first value after the second one."""

    def __init__(self) -> None:
        self._second_done = threading.Event()

    def __call__(self, value: int) -> int:
        if value == 1:
            assert self._second_done.wait(TIMEOUT)
        else:
            self._second_done.set()
        return value


def test_results_in_order_of_loadings():
    step = Step(SecondFirst())

    with ThreadPoolExecutor(max_workers=2) as executor:
        result = run_concurrently(fetch_all(step, [1, 2]), executor)

    assert result == [1, 2]


def fail_first(value: int) -> int:
    if value == 1:
        raise ValueError(value)
    return value


def test_error_stops_calls():
    step = Step(fail_first)

    with ThreadPoolExecutor(max_workers=1) as executor:
        with pytest.raises(ValueError, match="1"):
            run_concurrently(fetch_all(step, [1, 2, 3]), executor)

        assert step.calls == [1]
        assert executor.submit(int).result() == 0


def check_response(step: Step, value: int) -> Loading[object]:
    response = yield Call(step, [value], {})
    if response == 0:
        raise TypeError(response)
    return response


class FailFirstReturnZero:
    """The first call fails, the second one then returns a wrong response."""

    def __init__(self) -> None:
        self._failed = threading.Event()

    def __call__(self, value: int) -> int:
        if value == 1:
            self._failed.set()
            raise ValueError(value)
        assert self._failed.wait(TIMEOUT)
        return 0


def test_first_error_of_client_is_raised():
    step = Step(FailFirstReturnZero())
    loading = gather([check_response(step, value) for value in [1, 2]])
    with (
        ThreadPoolExecutor(max_workers=2) as executor,
        pytest.raises(ValueError, match="1"),
    ):
        run_concurrently(loading, executor)


class FailingExecutor:
    """Executor failing on the second call, the first one waits in a pool."""

    def __init__(self, pool: ThreadPoolExecutor) -> None:
        self._pool = pool
        self._submitted = 0

    def submit(self, fn: Callable[[], _T], /) -> "Future[_T]":
        self._submitted += 1
        if self._submitted > 1:
            raise RuntimeError(self._submitted)
        return self._pool.submit(fn)


def test_cancelled_calls_are_not_awaited():
    release = threading.Event()
    step = Step()
    with ThreadPoolExecutor(max_workers=1) as pool:
        busy = pool.submit(release.wait, TIMEOUT)

        with pytest.raises(RuntimeError):
            run_concurrently(fetch_all(step, [1, 2]), FailingExecutor(pool))
        release.set()

        assert busy.result()  # the pool was not waited for
    assert step.calls == []


@pytest.mark.asyncio
async def test_async_one_by_one():
    step = Step(lambda value: value * 10)

    assert await run_async(fetch_all(step, [1, 2])) == [10, 20]
    assert step.most_active == 1


@pytest.mark.asyncio
async def test_async_error_stops_calls():
    step = Step(fail_first)
    executor = AsyncioExecutor(max_workers=1)

    with pytest.raises(ValueError, match="1"):
        await run_concurrently_async(fetch_all(step, [1, 2, 3]), executor)

    assert step.calls == [1]
    assert await executor.submit(lambda: asyncio.sleep(0, result=1)) == 1


@pytest.mark.asyncio
async def test_async_limit_of_workers():
    step = Step()
    executor = AsyncioExecutor(max_workers=2)

    result = await run_concurrently_async(fetch_all(step, [1, 2, 3]), executor)

    assert result == [1, 2, 3]
    assert step.most_active == 2


@pytest.mark.asyncio
async def test_shared_async_executor():
    step = Step()
    executor = AsyncioExecutor(max_workers=3)

    await asyncio.gather(
        run_concurrently_async(fetch_all(step, [1, 2, 3]), executor),
        run_concurrently_async(fetch_all(step, [4, 5, 6]), executor),
    )

    assert step.most_active == 3


class BlockingStep(Step):
    """Step waiting until its call is cancelled."""

    def __init__(self) -> None:
        super().__init__()
        self.started = asyncio.Event()

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        self._start(args)
        self.started.set()
        try:
            await asyncio.sleep(TIMEOUT)
        finally:
            self._stop()
        return args[0]


@pytest.mark.asyncio
async def test_async_cancellation():
    step = BlockingStep()
    executor = AsyncioExecutor(max_workers=1)
    task = asyncio.ensure_future(
        run_concurrently_async(fetch_all(step, [1, 2]), executor),
    )
    await step.started.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert (step.calls, step.active) == ([1], 0)
    assert await executor.submit(lambda: asyncio.sleep(0, result=1)) == 1


@pytest.mark.parametrize("workers", [0, 1.5])
def test_wrong_number_of_workers(workers: int):
    with pytest.raises(NonPositiveLimitError):
        AsyncioExecutor(max_workers=workers)


@pytest.mark.asyncio
@pytest.mark.parametrize("switches", [0, 1, 2, 3])
async def test_nothing_starts_after_cancellation(switches: int):
    step = BlockingStep()
    executor = AsyncioExecutor(max_workers=2)
    task = asyncio.ensure_future(
        run_concurrently_async(fetch_all(step, [1, 2, 3]), executor),
    )
    for _ in range(switches):
        await asyncio.sleep(0)
    started = list(step.calls)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert step.calls == started
    assert step.active == 0


class CleanupStep(BlockingStep):
    """Step cleaning up asynchronously when its call is cancelled."""

    def __init__(self) -> None:
        super().__init__()
        self.cleaning = asyncio.Event()
        self.cleaned = asyncio.Event()

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        try:
            return await super().call_async(args, kwargs)
        finally:
            self.cleaning.set()
            for _ in range(3):
                await asyncio.sleep(0)
            self.cleaned.set()


@pytest.mark.asyncio
async def test_cleanup_of_cancelled_call():
    step = CleanupStep()
    executor = AsyncioExecutor(max_workers=1)
    task = asyncio.ensure_future(
        run_concurrently_async(fetch_all(step, [1]), executor),
    )
    await step.started.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert step.cleaned.is_set()


@pytest.mark.asyncio
async def test_cleanup_of_cancelled_direct_call():
    step = CleanupStep()
    runner = AsyncRunner(AsyncioExecutor(max_workers=1))
    task = asyncio.ensure_future(
        runner.call(partial(step.call_async, [1], {})),
    )
    await step.started.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert step.cleaned.is_set()


class YieldingStep(Step):
    """Calls yield once, the second one tells it is about to finish."""

    def __init__(self) -> None:
        super().__init__()
        self.finishing = asyncio.Event()

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        value = self._start(args)
        try:
            await asyncio.sleep(0)
            if value == 2:
                self.finishing.set()
            return value
        finally:
            self._stop()


@pytest.mark.asyncio
async def test_nothing_starts_after_cancellation_of_finished_wait():
    step = YieldingStep()
    executor = AsyncioExecutor(max_workers=2)
    task = asyncio.ensure_future(
        run_concurrently_async(fetch_all(step, [1, 2, 3, 4]), executor),
    )
    await step.finishing.wait()
    started = list(step.calls)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert step.calls == started


@pytest.mark.asyncio
async def test_repeated_cancellation_keeps_cleanup():
    step = CleanupStep()
    executor = AsyncioExecutor(max_workers=1)
    task = asyncio.ensure_future(
        run_concurrently_async(fetch_all(step, [1]), executor),
    )
    await step.started.wait()
    task.cancel()
    await step.cleaning.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert step.cleaned.is_set()


@pytest.mark.asyncio
async def test_cancellation_without_executor():
    step = CleanupStep()
    task = asyncio.ensure_future(run_async(fetch_all(step, [1, 2])))
    await step.started.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert (step.calls, step.cleaned.is_set()) == ([1], True)


class SwallowingStep(BlockingStep):
    """Step returning a result even when its call is cancelled."""

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        with contextlib.suppress(asyncio.CancelledError):
            await super().call_async(args, kwargs)
        return args[0]


@pytest.mark.asyncio
async def test_swallowed_cancellation_without_executor():
    step = SwallowingStep()
    task = asyncio.ensure_future(run_async(fetch_all(step, [1, 2])))
    await step.started.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert step.calls == [1]

