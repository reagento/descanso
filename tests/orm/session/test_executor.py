"""Sessions calling methods concurrently through executors."""

import asyncio
import threading
from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import TypeVar

import pytest

from descanso.orm import (
    AsyncioExecutor,
    AsyncSession,
    MissingFieldError,
    OffsetPagination,
    Registry,
    Relationship,
    Session,
    batch,
    field,
    local,
    remote,
    select,
    single,
    source,
)
from ..database import Database, DatabaseError
from ..mapping import retort
from ..models import Article, Comment, CommentsPage, Tag, TagsResponse, User
from ..repository import Repository
from ..rows import make_comment
from ..search import CommentSearch, SearchSession, SearchSources
from ..sources import RepositorySession

TIMEOUT = 5
_ResultT = TypeVar("_ResultT")


@pytest.fixture
def executor() -> Iterator[ThreadPoolExecutor]:
    with ThreadPoolExecutor(max_workers=4) as pool:
        yield pool


def test_same_result_and_calls(
    mappers: Registry,
    repository: Repository,
    db: Database,
    executor: ThreadPoolExecutor,
    expected_articles: list[Article],
):
    session = RepositorySession(
        mappers, {Repository: repository}, executor=executor,
    )

    assert session.articles() == expected_articles
    assert db.calls == {"articles": 1, "users": 2, "tags": 1, "comments": 1}


class OverlappingRepository(Repository):
    """Repository with calls waiting for each other.

    The first two calls of users wait for each other if `overlap` is set,
    comments of the first article are returned after the ones of the second
    if `reverse` is set.
    """

    def __init__(self, db: Database, *, overlap: bool, reverse: bool) -> None:
        super().__init__(db)
        self.barrier = threading.Barrier(2, timeout=TIMEOUT)
        self.waiting_users = 2 if overlap else 0
        self.reverse = reverse
        self.second_done = threading.Event()
        self.lock = threading.Lock()

    def get_users(self, ids: Sequence[int]) -> list[User]:
        with self.lock:
            wait = self.waiting_users > 0
            self.waiting_users -= 1
        if wait:
            self.barrier.wait()
        return super().get_users(ids)

    def get_article_comments(
        self,
        parent_id: int,
        offset: int = 0,
        limit: int = 1,
    ) -> CommentsPage:
        if self.reverse and parent_id == 1:
            assert self.second_done.wait(TIMEOUT)
        page = self.db.get_comments([parent_id], offset, limit)
        if parent_id == 2:
            self.second_done.set()
        return retort.load(page, CommentsPage)


class ConcurrentSession(Session):
    articles = source(Repository.get_articles, model=Article)
    users = source(
        OverlappingRepository.get_users,
        model=User,
        by={"id": batch("ids", size=1)},
    )
    tags = source(
        Repository.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
    )
    comments = source(
        OverlappingRepository.get_article_comments,
        model=Comment,
        path=field.data.comments,
        by={"parent_id": single("parent_id")},
        pagination=OffsetPagination(limit=1, total=field.meta.total),
    )


def test_batches_run_concurrently(
    mappers: Registry,
    db: Database,
    executor: ThreadPoolExecutor,
    expected_articles: list[Article],
):
    repository = OverlappingRepository(db, overlap=True, reverse=False)
    session = ConcurrentSession(
        mappers, {OverlappingRepository: repository}, executor=executor,
    )

    assert session.articles() == expected_articles


def test_reversed_completion_keeps_order(
    mappers: Registry,
    db: Database,
    executor: ThreadPoolExecutor,
    expected_articles: list[Article],
):
    db.comments.append(make_comment(12, parent_id=2, author_id=3))
    repository = OverlappingRepository(db, overlap=False, reverse=True)
    session = ConcurrentSession(
        mappers, {OverlappingRepository: repository}, executor=executor,
    )

    first, second = session.articles()

    assert first.comments == expected_articles[0].comments
    assert [comment.id for comment in second.comments] == [12]
    assert second.comments[0].author is first.comments[0].author


def test_chain_with_one_worker(
    mappers: Registry,
    repository: Repository,
    db: Database,
):
    db.comments.append(make_comment(12, parent_id=1, author_id=1))
    search = CommentSearch(db)
    clients = {Repository: repository, CommentSearch: search}

    with ThreadPoolExecutor(max_workers=1) as executor:
        session = SearchSession(mappers, clients, executor=executor)
        article = session.articles()[0]

    assert [comment.id for comment in article.comments] == [10, 11, 12]


def test_lazy_pages(
    mappers: Registry,
    repository: Repository,
    db: Database,
    executor: ThreadPoolExecutor,
):
    session = RepositorySession(
        mappers, {Repository: repository}, executor=executor,
    )

    assert next(session.article_pages.iterate()).id == 1
    assert db.calls["articles/page"] == 1


def test_failed_operation(
    mappers: Registry,
    repository: Repository,
    db: Database,
    executor: ThreadPoolExecutor,
):
    db.comments = [make_comment(i, 1, 1) for i in range(60)]
    db.failing_offsets = {50}
    session = RepositorySession(
        mappers, {Repository: repository}, executor=executor,
    )

    with pytest.raises(DatabaseError):
        session.articles()

    assert session.identity_map.find(User, 1) is None
    assert len(session.articles()[0].comments) == 60


class CountingRepository(Repository):
    """Async methods counting concurrent calls of all its instances."""

    def __init__(self, db: Database, counter: "ConcurrencyCounter") -> None:
        super().__init__(db)
        self.counter = counter

    async def articles_async(self, limit: int = 2) -> list[Article]:
        articles = self.get_articles(0, limit)
        return await self.counter.track(articles, blocking=False)

    async def users_async(self, ids: Sequence[int]) -> list[User]:
        return await self.counter.track(self.get_users(ids))

    async def tags_async(self, ids: Sequence[int]) -> TagsResponse:
        return await self.counter.track(self.get_tags(ids))

    async def comments_async(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 50,
    ) -> CommentsPage:
        page = self.get_comments(parent_ids, offset, limit)
        return await self.counter.track(page)


class ConcurrencyCounter:
    """Counter of concurrent async calls, keeps the largest number.

    If `blocked` is set, calls except the ones of articles wait until they
    are cancelled, `swallow` makes them return the result anyway.
    """

    def __init__(
        self,
        *,
        blocked: bool = False,
        swallow: bool = False,
    ) -> None:
        self.active = 0
        self.most_active = 0
        self.blocked = blocked
        self.swallow = swallow
        self.started = asyncio.Event()

    async def track(
        self,
        result: _ResultT,
        *,
        blocking: bool = True,
    ) -> _ResultT:
        self.active += 1
        self.most_active = max(self.most_active, self.active)
        try:
            if self.blocked and blocking:
                await self._block()
            for _ in range(3):
                await asyncio.sleep(0)
        finally:
            self.active -= 1
        return result

    async def _block(self) -> None:
        self.started.set()
        try:
            await asyncio.sleep(TIMEOUT)
        except asyncio.CancelledError:
            if not self.swallow:
                raise


class AsyncBlogSession(AsyncSession):
    articles = source(CountingRepository.articles_async, model=Article)
    users = source(
        CountingRepository.users_async,
        model=User,
        by={"id": batch("ids", size=1)},
    )
    tags = source(
        CountingRepository.tags_async,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
    )
    comments = source(
        CountingRepository.comments_async,
        model=Comment,
        path=field.data.comments,
        by={"parent_id": "parent_ids"},
        pagination=OffsetPagination(limit=50, total=field.meta.total),
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("workers", [1, 4])
async def test_async_same_result(
    mappers: Registry,
    db: Database,
    expected_articles: list[Article],
    workers: int,
):
    counter = ConcurrencyCounter()
    clients = {CountingRepository: CountingRepository(db, counter)}
    executor = AsyncioExecutor(max_workers=workers)
    session = AsyncBlogSession(mappers, clients, executor=executor)

    assert await session.articles() == expected_articles
    assert counter.most_active <= workers


@pytest.mark.asyncio
async def test_shared_executor(mappers: Registry, db: Database):
    counter = ConcurrencyCounter()
    executor = AsyncioExecutor(max_workers=2)
    first, second = (
        AsyncBlogSession(
            mappers,
            {CountingRepository: CountingRepository(db, counter)},
            executor=executor,
        )
        for _ in range(2)
    )

    await asyncio.gather(first.articles(), second.articles(limit=3))

    assert counter.most_active == 2


@pytest.mark.asyncio
async def test_async_failed_operation(mappers: Registry, db: Database):
    db.comments = [make_comment(i, 1, 1) for i in range(60)]
    db.failing_offsets = {50}
    repository = CountingRepository(db, ConcurrencyCounter())
    clients = {CountingRepository: repository}
    executor = AsyncioExecutor(max_workers=2)
    session = AsyncBlogSession(mappers, clients, executor=executor)

    with pytest.raises(DatabaseError):
        await session.articles()

    assert session.identity_map.find(User, 1) is None
    assert len((await session.articles())[0].comments) == 60


@dataclass
class Entry:
    """Model with two keys of users and tags between them."""

    id: int
    author_id: int
    tag_ids: list[int]
    editor_email: str
    author: User | None = None
    tags: list[Tag] = dataclass_field(default_factory=list)
    editors: list[User] = dataclass_field(default_factory=list)


def entry_mappers() -> Registry:
    mappers = Registry()
    mappers.map_imperatively(
        Entry,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
            "tags": Relationship(Tag, remote.id.in_(local.tag_ids)),
            "editors": Relationship(User, local.editor_email == remote.email),
        },
    )
    mappers.map_imperatively(User)
    mappers.map_imperatively(Tag)
    mappers.configure()
    return mappers


class EntryLookups:
    """Sources of entries except users by primary key."""

    users_by_email = source(
        Repository.get_users_by_email,
        model=User,
        by={"email": "emails"},
    )
    tags = source(
        Repository.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
    )


class EntrySession(EntryLookups, Session):
    users = source(Repository.get_users, model=User, by={"id": "ids"})


def test_order_of_calls_without_executor(
    repository: Repository,
    db: Database,
):
    session = EntrySession(entry_mappers(), {Repository: repository})

    entry = session.populate(Entry(1, 1, [3], "user2@test"))

    assert entry.author == User(1, "user1")
    assert entry.editors == [User(2, "user2")]
    assert list(db.calls) == ["users", "tags", "users/email"]


class SingleUserRepository(Repository):
    """Repository returning a user without a primary key first."""

    def __init__(self, db: Database) -> None:
        super().__init__(db)
        self.requested: list[int] = []

    def get_user(self, user_id: int) -> User:
        self.requested.append(user_id)
        return User(None, "broken")  # type: ignore[arg-type]


class SingleUserSession(EntryLookups, Session):
    users = source(
        SingleUserRepository.get_user,
        model=User,
        by={"id": single("user_id")},
    )


def test_chunk_is_checked_before_next_one(db: Database):
    repository = SingleUserRepository(db)
    session = SingleUserSession(
        entry_mappers(), {SingleUserRepository: repository},
    )

    with pytest.raises(MissingFieldError):
        session.populate([Entry(1, 1, [], ""), Entry(2, 2, [], "")])

    assert repository.requested == [1]


class PagedReferenceSession(SearchSources, Session):
    search = select(
        CommentSearch.reference_page,
        model=Comment,
        keys=field.refs,
        by={"parent_id": "parent_ids"},
        resolve_by="external_id",
        pagination=OffsetPagination(limit=1, total=field.count),
    )
    resolve = select(
        CommentSearch.resolve,
        model=Comment,
        keys=field.each().id,
        group_by=field.each().external_id,
        by={"external_id": batch("external_ids", size=1)},
    )


def test_select_chain_with_one_worker(
    mappers: Registry,
    repository: Repository,
    db: Database,
    expected_articles: list[Article],
):
    search = CommentSearch(db)
    clients = {Repository: repository, CommentSearch: search}

    with ThreadPoolExecutor(max_workers=1) as executor:
        session = PagedReferenceSession(mappers, clients, executor=executor)
        articles = session.articles()

    assert articles == expected_articles
    assert [call for call, _ in search.calls].count("reference_page") == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("swallow", [False, True])
@pytest.mark.parametrize("workers", [None, 2])
async def test_cancelled_operation(
    mappers: Registry,
    db: Database,
    swallow: bool,  # noqa: FBT001
    workers: int | None,
):
    counter = ConcurrencyCounter(blocked=True, swallow=swallow)
    clients = {CountingRepository: CountingRepository(db, counter)}
    executor = None if workers is None else AsyncioExecutor(workers)
    session = AsyncBlogSession(mappers, clients, executor=executor)
    task = asyncio.ensure_future(session.articles())
    await counter.started.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert session.identity_map.find(Article, 1) is None
    assert counter.active == 0


class DirectSession(AsyncBlogSession):
    direct_users = source(CountingRepository.users_async, model=User)


@pytest.mark.asyncio
async def test_cancelled_direct_call(mappers: Registry, db: Database):
    counter = ConcurrencyCounter(blocked=True, swallow=True)
    clients = {CountingRepository: CountingRepository(db, counter)}
    executor = AsyncioExecutor(max_workers=1)
    session = DirectSession(mappers, clients, executor=executor)
    task = asyncio.ensure_future(session.direct_users(ids=[1]))
    await counter.started.wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert session.identity_map.find(User, 1) is None


@pytest.mark.asyncio
async def test_failed_operation_does_not_stop_other(
    mappers: Registry,
    db: Database,
):
    db.comments = [make_comment(i, 1, 1) for i in range(60)]
    executor = AsyncioExecutor(max_workers=2)
    failing, working = (
        AsyncBlogSession(
            mappers,
            {CountingRepository: CountingRepository(db, ConcurrencyCounter())},
            executor=executor,
        )
        for _ in range(2)
    )
    db.failing_offsets = {50}

    results = await asyncio.gather(
        failing.articles(), working.articles(), return_exceptions=True,
    )

    assert sum(isinstance(item, DatabaseError) for item in results) == 1
    assert sum(isinstance(item, list) for item in results) == 1


class SignalRepository(Repository):
    """Tags are returned after users are found by email."""

    def __init__(self, db: Database) -> None:
        super().__init__(db)
        self.found_by_email = threading.Event()

    def slow_tags(self, ids: Sequence[int]) -> TagsResponse:
        assert self.found_by_email.wait(TIMEOUT)
        return self.get_tags(ids)

    def signal_users(self, emails: Sequence[str]) -> list[User]:
        users = self.get_users_by_email(emails)
        self.found_by_email.set()
        return users


class SignalSession(Session):
    users = source(Repository.get_users, model=User, by={"id": "ids"})
    users_by_email = source(
        SignalRepository.signal_users,
        model=User,
        by={"email": "emails"},
    )
    tags = source(
        SignalRepository.slow_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
    )


def test_branches_do_not_wait_for_each_other(db: Database):
    repository = SignalRepository(db)

    with ThreadPoolExecutor(max_workers=2) as executor:
        session = SignalSession(
            entry_mappers(), {SignalRepository: repository}, executor=executor,
        )
        entry = session.populate(Entry(1, 1, [3], "user2@test"))

    assert entry.tags == [Tag(3, "tag3")]


class BrokenCommentsRepository(Repository):
    """Comments have no key of their author."""

    def __init__(self, db: Database) -> None:
        super().__init__(db)
        self.requested: list[int] = []

    def comments_of(self, parent_id: int) -> list[Comment]:
        self.requested.append(parent_id)
        page = self.get_comments([parent_id])
        comments = page.data.comments
        for comment in comments:
            del comment.author_id
        return comments

    def comments_with_copies(self, parent_id: int) -> list[Comment]:
        """Return comments and their copies without keys of authors."""
        comments = self.get_comments([parent_id]).data.comments
        copies = self.comments_of(parent_id)
        return [*comments, *copies]


class BrokenCommentsSession(Session):
    users = source(Repository.get_users, model=User, by={"id": "ids"})
    tags = source(
        Repository.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
    )
    comments = source(
        BrokenCommentsRepository.comments_of,
        model=Comment,
        by={"parent_id": single("parent_id")},
    )


def test_keys_are_checked_before_next_chunk(
    mappers: Registry,
    db: Database,
):
    repository = BrokenCommentsRepository(db)
    session = BrokenCommentsSession(
        mappers, {BrokenCommentsRepository: repository},
    )

    with pytest.raises(MissingFieldError):
        session.populate(repository.get_articles())

    assert repository.requested == [1]


@pytest.mark.asyncio
@pytest.mark.parametrize("switches", [1, 2, 3])
async def test_cancelled_before_start(
    mappers: Registry,
    db: Database,
    switches: int,
):
    counter = ConcurrencyCounter(blocked=True)
    clients = {CountingRepository: CountingRepository(db, counter)}
    executor = AsyncioExecutor(max_workers=1)
    session = DirectSession(mappers, clients, executor=executor)
    task = asyncio.ensure_future(session.direct_users(ids=[1]))
    for _ in range(switches):
        await asyncio.sleep(0)
    started = counter.started.is_set()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert counter.started.is_set() == started  # nothing starts after it


class CommentCopiesSession(Session):
    users = source(Repository.get_users, model=User, by={"id": "ids"})
    tags = source(
        Repository.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": "ids"},
    )
    comments = source(
        BrokenCommentsRepository.comments_with_copies,
        model=Comment,
        by={"parent_id": single("parent_id")},
    )


def test_dropped_copies_are_not_checked(
    mappers: Registry,
    db: Database,
):
    repository = BrokenCommentsRepository(db)
    session = CommentCopiesSession(
        mappers, {BrokenCommentsRepository: repository},
    )

    first, _ = session.populate(repository.get_articles())

    assert [comment.id for comment in first.comments] == [10, 11, 10, 11]
    assert first.comments[0] is first.comments[2]
