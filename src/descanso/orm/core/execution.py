"""Execution of loading: calls of methods, one by one or concurrently.

Loading is a generator yielding `Call` to get a response of a method or
`Group` to run independent loadings and get their results in order.
Without an executor `run()` and `run_async()` execute everything one by
one. With an executor calls of independent loadings run concurrently,
results are still taken in the same order.
"""

import asyncio
import contextlib
import threading
from collections.abc import (
    Awaitable,
    Callable,
    Generator,
    Mapping,
    Sequence,
)
from concurrent.futures import FIRST_COMPLETED, Future, wait
from dataclasses import dataclass
from functools import partial
from typing import Generic, Protocol, TypeVar

from descanso.orm.core.errors import NonPositiveLimitError
from descanso.orm.core.fetch.steps import StepSpec

_T = TypeVar("_T")


class StepCall(Protocol):
    """Source or select bound to a client: calls its method."""

    @property
    def spec(self) -> StepSpec[object]:
        raise NotImplementedError

    def call(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        raise NotImplementedError

    async def call_async(
        self,
        args: Sequence[object],
        kwargs: Mapping[str, object],
    ) -> object:
        raise NotImplementedError


@dataclass(frozen=True)
class Call:
    """Call of a method requested by loading, send back its response."""

    step: StepCall
    args: Sequence[object]
    kwargs: Mapping[str, object]


class Group:
    """Independent loadings requested by loading, send back None.

    `runs()` are the loadings to execute, they store their results.
    """

    def runs(self) -> list["Loading[None]"]:
        raise NotImplementedError


Loading = Generator[Call | Group, object, _T]


class Gather(Group, Generic[_T]):
    """Independent loadings and their results in order of the loadings."""

    def __init__(self, loadings: Sequence[Loading[_T]]) -> None:
        self._loadings = loadings
        self._results: dict[int, _T] = {}

    def runs(self) -> list[Loading[None]]:
        return [
            self._store(index, loading)
            for index, loading in enumerate(self._loadings)
        ]

    def results(self) -> list[_T]:
        return [self._results[index] for index in range(len(self._loadings))]

    def _store(self, index: int, loading: Loading[_T]) -> Loading[None]:
        self._results[index] = yield from loading


def gather(loadings: Sequence[Loading[_T]]) -> Loading[list[_T]]:
    """Run independent loadings, return their results in their order.

    Loadings must not depend on each other, they may run concurrently.
    """
    group = Gather(loadings)
    yield group
    return group.results()


class Executor(Protocol):
    """Pool running sync calls of `Session`, such as `ThreadPoolExecutor`.

    `submit(fn)` calls `fn()`, usually in another thread, and returns
    a `concurrent.futures.Future` of its result at once. The session waits
    for these futures, on an error it cancels not finished ones.
    """

    def submit(self, fn: Callable[[], _T], /) -> Future[_T]:
        raise NotImplementedError


class AsyncExecutor(Protocol):
    """Pool running async calls of `AsyncSession`, such as `AsyncioExecutor`.

    `submit(fn)` gets a function returning a coroutine and returns an
    `asyncio.Future` of its result at once. The session waits for these
    futures, on an error it cancels not finished ones.
    """

    def submit(
        self,
        fn: Callable[[], Awaitable[_T]],
        /,
    ) -> "asyncio.Future[_T]":
        raise NotImplementedError


class AsyncioExecutor(AsyncExecutor):
    """Limit of concurrent async calls shared by sessions getting it.

    Create it in the event loop of the sessions and pass to their
    `executor`, it needs no closing. At most `max_workers` calls run at
    once, other calls wait for a place, a call cancelled while waiting is
    not started. Sync methods of clients take places too and block the
    event loop while they work. Raises
    `NonPositiveLimitError` if `max_workers` is not positive.
    """

    def __init__(self, max_workers: int) -> None:
        if not isinstance(max_workers, int) or max_workers <= 0:
            raise NonPositiveLimitError("max_workers", max_workers)
        self._slots = asyncio.Semaphore(max_workers)

    def submit(
        self,
        fn: Callable[[], Awaitable[_T]],
        /,
    ) -> "asyncio.Future[_T]":
        return asyncio.create_task(self._execute(fn))

    async def _execute(self, fn: Callable[[], Awaitable[_T]]) -> _T:
        async with self._slots:
            return await fn()


def run(loading: Loading[_T]) -> _T:
    """Execute loading calling sync methods one by one."""
    value: object = None
    while True:
        try:
            request = loading.send(value)
        except StopIteration as stop:
            return stop.value
        if isinstance(request, Call):
            value = request.step.call(request.args, request.kwargs)
        else:
            for child in request.runs():
                run(child)
            value = None


async def run_async(loading: Loading[_T]) -> _T:
    """Execute loading calling async methods one by one."""
    value: object = None
    while True:
        try:
            request = loading.send(value)
        except StopIteration as stop:
            return stop.value
        if isinstance(request, Call):
            fn = partial(request.step.call_async, request.args, request.kwargs)
            value = await await_call(fn, start_task)
        else:
            for child in request.runs():
                await run_async(child)
            value = None


class Task:
    """Loading executed by a scheduler and the group it waits for."""

    def __init__(
        self,
        loading: Loading[object],
        parent: "Task | None",
    ) -> None:
        self.loading = loading
        self.parent = parent
        self.waiting = 0


class Scheduler(Generic[_T]):
    """Loadings waiting for calls, every ready call can run concurrently.

    Submit calls returned by `take_calls()` and pass their responses to
    `deliver()` in any order until `finished` is true, then get `result()`.
    Errors of loadings are raised by `deliver()`.
    """

    def __init__(self, loading: Loading[_T]) -> None:
        self._ready: list[tuple[Task, Call]] = []
        self._result: list[_T] = []
        self._advance(Task(self._finish(loading), None), None)

    @property
    def finished(self) -> bool:
        return bool(self._result)

    def result(self) -> _T:
        return self._result[0]

    def take_calls(self) -> list[tuple[Task, Call]]:
        """Return calls ready to be submitted with their loadings."""
        ready, self._ready = self._ready, []
        return ready

    def deliver(self, task: Task, response: object) -> None:
        """Take the response to the call of the loading."""
        self._advance(task, response)

    def _finish(self, loading: Loading[_T]) -> Loading[None]:
        self._result.append((yield from loading))

    def _advance(self, task: Task, value: object) -> None:
        try:
            request = task.loading.send(value)
        except StopIteration:
            self._resume_parent(task)
            return
        if isinstance(request, Call):
            self._ready.append((task, request))
            return
        runs = request.runs()
        task.waiting = len(runs)
        if not runs:
            self._advance(task, None)
        for child in runs:
            self._advance(Task(child, task), None)

    def _resume_parent(self, task: Task) -> None:
        parent = task.parent
        if parent is None:
            return
        parent.waiting -= 1
        if not parent.waiting:
            self._advance(parent, None)


class SkippedCallError(Exception):
    """Call is not started because its operation has failed."""


class Operation:
    """Calls of one concurrent execution, they stop after its first error.

    Calls check the state right before calling a method, so calls waiting
    for a place in the executor are not started after an error.
    """

    def __init__(self) -> None:
        self.stopped = False
        self.error: BaseException | None = None
        self._lock = threading.Lock()

    def stop(self, error: BaseException | None = None) -> None:
        """Stop calls, the first error of a call is kept."""
        with self._lock:
            if self.error is None:
                self.error = error
            self.stopped = True

    def check(self) -> None:
        """Raise the first error of a call if there is one."""
        if self.error is not None:
            raise self.error

    def call(self, call: Call) -> object:
        """Call the method unless the operation is stopped, keep its error."""
        if self.stopped:
            raise SkippedCallError
        try:
            return call.step.call(call.args, call.kwargs)
        except BaseException as error:
            self.stop(error)
            raise

    async def call_async(self, call: Call) -> object:
        """Call the method unless the operation is stopped, keep its error."""
        if self.stopped:
            raise SkippedCallError
        try:
            return await call.step.call_async(call.args, call.kwargs)
        except BaseException as error:
            self.stop(error)
            raise

    def result(
        self,
        future: "Future[object] | asyncio.Future[object]",
    ) -> object:
        """Return the result of a finished call.

        After an error of any call the first error of the operation is
        raised instead.
        """
        try:
            value = future.result()
        except BaseException:
            self.check()
            raise
        self.check()
        return value


def run_concurrently(loading: Loading[_T], executor: Executor) -> _T:
    """Execute loading submitting sync calls to the executor.

    On an error calls are not started any more, submitted ones are
    cancelled, running ones are awaited, then the first error is raised.
    """
    scheduler = Scheduler(loading)
    operation = Operation()
    futures: dict[Future[object], Task] = {}
    try:
        while not scheduler.finished:
            for task, call in scheduler.take_calls():
                operation.check()
                future = executor.submit(partial(operation.call, call))
                futures[future] = task
            done, _ = wait(futures, return_when=FIRST_COMPLETED)
            for future in done:
                task = futures.pop(future)
                scheduler.deliver(task, operation.result(future))
    except BaseException:
        operation.stop()
        wait([future for future in futures if not future.cancel()])
        raise
    return scheduler.result()


async def run_concurrently_async(
    loading: Loading[_T],
    executor: AsyncExecutor,
) -> _T:
    """Execute loading submitting async calls to the executor.

    On an error or cancellation calls are not started any more, not
    finished ones are cancelled and awaited, then the first error is raised.
    """
    scheduler = Scheduler(loading)
    operation = Operation()
    calls: AsyncCalls[object] = AsyncCalls()
    futures: dict[asyncio.Future[object], Task] = {}
    try:
        while not scheduler.finished:
            for task, call in scheduler.take_calls():
                operation.check()
                future = executor.submit(partial(operation.call_async, call))
                futures[future] = task
                calls.add(future)
            for future in await calls.finished():
                task = futures.pop(future)
                scheduler.deliver(task, operation.result(future))
    except BaseException:
        operation.stop()
        await calls.close()
        raise
    return scheduler.result()


async def await_call(
    fn: Callable[[], Awaitable[_T]],
    submit: Callable[[Callable[[], Awaitable[_T]]], "asyncio.Future[_T]"],
) -> _T:
    """Return the result of a call run as a separate task.

    A cancellation reaches the call at once and is raised even if the
    client catches it and returns a result.
    """
    future = submit(fn)
    calls: AsyncCalls[_T] = AsyncCalls()
    calls.add(future)
    try:
        await calls.finished()
    except BaseException:
        await calls.close()
        raise
    return future.result()


def start_task(fn: Callable[[], Awaitable[_T]]) -> "asyncio.Future[_T]":
    return asyncio.ensure_future(fn())


class AsyncCalls(Generic[_T]):
    """Running async calls and the ones finished since the last wait.

    Await `finished()` to get finished calls. If the waiting task is
    cancelled, not finished calls are cancelled at once, so none of them
    starts after the cancellation. After an error `close()` cancels and
    awaits them.
    """

    def __init__(self) -> None:
        self._running: set[asyncio.Future[_T]] = set()
        self._finished: list[asyncio.Future[_T]] = []
        self._waiter: asyncio.Future[None] | None = None
        self._cancelled = False

    def add(self, future: "asyncio.Future[_T]") -> None:
        self._running.add(future)
        future.add_done_callback(self._finish)

    async def finished(self) -> list["asyncio.Future[_T]"]:
        """Return calls finished since the last call, wait for one."""
        if not self._finished:
            self._waiter = CancellingWaiter(self.cancel)
            await self._waiter
        finished, self._finished = self._finished, []
        return finished

    def cancel(self) -> None:
        """Cancel running calls once."""
        if self._cancelled:
            return
        self._cancelled = True
        for future in self._running:
            future.cancel()

    async def close(self) -> None:
        """Cancel running calls and wait until they finish.

        Repeated cancellations of the waiting task do not interrupt cleanup
        of the calls.
        """
        self.cancel()
        waiting = asyncio.gather(
            *self._running, *self._finished, return_exceptions=True,
        )
        while not waiting.done():
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(waiting)

    def _finish(self, future: "asyncio.Future[_T]") -> None:
        if not future.cancelled():
            future.exception()  # an error is raised by its loading if needed
        self._running.discard(future)
        self._finished.append(future)
        if self._waiter is not None and not self._waiter.done():
            self._waiter.set_result(None)


class CancellingWaiter(asyncio.Future[None]):
    """Future calling `on_cancel` when the waiting task is cancelled.

    It is called even if the future is done already: the waiting task may
    be cancelled before it wakes up.
    """

    def __init__(self, on_cancel: Callable[[], None]) -> None:
        super().__init__()
        self._on_cancel = on_cancel

    def cancel(self, msg: object = None) -> bool:
        self._on_cancel()
        return super().cancel(msg)


class Runner:
    """Execution of sync loadings and calls, with an executor or without."""

    def __init__(self, executor: Executor | None) -> None:
        self._executor = executor

    def run(self, loading: Loading[_T]) -> _T:
        if self._executor is None:
            return run(loading)
        return run_concurrently(loading, self._executor)

    def call(self, fn: Callable[[], _T]) -> _T:
        """Return the result of a call of a method of a client.

        If waiting is interrupted, the call is cancelled or awaited.
        """
        if self._executor is None:
            return fn()
        future = self._executor.submit(fn)
        try:
            return future.result()
        except BaseException:
            if not future.cancel():
                wait([future])
            raise


class AsyncRunner:
    """Execution of async loadings and calls, with an executor or without."""

    def __init__(self, executor: AsyncExecutor | None) -> None:
        self._executor = executor

    async def run(self, loading: Loading[_T]) -> _T:
        if self._executor is None:
            return await run_async(loading)
        return await run_concurrently_async(loading, self._executor)

    async def call(self, fn: Callable[[], Awaitable[_T]]) -> _T:
        """Return the result of a call of a method of a client.

        If waiting is cancelled, the call is cancelled and awaited, the
        cancellation is raised even if the client returns a result.
        """
        if self._executor is None:
            return await await_call(fn, start_task)
        return await await_call(fn, self._executor.submit)
