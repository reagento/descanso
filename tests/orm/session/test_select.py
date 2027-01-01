"""Chains of selects loading comments of articles."""

from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from dataclasses import dataclass
from dataclasses import field as dataclass_field

import pytest

from descanso.orm import (
    GroupingError,
    MissingRelatedError,
    OneResultError,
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
from ..database import Database
from ..mapping import make_registry
from ..models import Article, Comment, Tag, User
from ..repository import Repository
from ..rows import make_comment
from ..search import (
    AsyncCommentSearch,
    AsyncSearchSession,
    CommentSearch,
    MatchesSession,
    ReferenceSession,
    SearchSession,
    SearchSources,
    SingleSearchSession,
)


@pytest.fixture
def search(db: Database) -> CommentSearch:
    return CommentSearch(db)


def make_session(
    cls: Callable[..., Session],
    mappers: Registry,
    repository: Repository,
    search: CommentSearch,
) -> Session:
    return cls(mappers, {Repository: repository, CommentSearch: search})


@pytest.fixture
def session(
    mappers: Registry,
    repository: Repository,
    search: CommentSearch,
) -> SearchSession:
    return SearchSession(
        mappers, {Repository: repository, CommentSearch: search},
    )


def calls_of(search: CommentSearch, name: str) -> list[object]:
    return [argument for method, argument in search.calls if method == name]


@pytest.mark.parametrize(
    "cls",
    [SearchSession, SingleSearchSession, MatchesSession, ReferenceSession],
)
def test_chain(
    cls: Callable[..., Session],
    mappers: Registry,
    repository: Repository,
    search: CommentSearch,
    expected_articles: list[Article],
):
    session = make_session(cls, mappers, repository, search)

    articles = session.populate(repository.get_articles())

    assert articles == expected_articles
    assert calls_of(search, "get_comments") == [[10, 11]]


def test_keys_of_articles_are_joined(
    session: SearchSession,
    search: CommentSearch,
):
    session.populate(session.articles.all())

    assert calls_of(search, "search") == [[1, 2]]


def test_single_key_per_call(
    mappers: Registry,
    repository: Repository,
    search: CommentSearch,
):
    session = make_session(SingleSearchSession, mappers, repository, search)

    session.populate(repository.get_articles())

    assert calls_of(search, "search_one") == [1, 2]


def test_known_models_are_not_requested(
    session: SearchSession,
    search: CommentSearch,
):
    known = session.get(Comment, 10)

    article = session.articles()[0]

    assert article.comments[0] is known
    assert calls_of(search, "get_comments") == [[10], [11]]


def test_search_runs_for_known_models(
    session: SearchSession,
    search: CommentSearch,
):
    session.get(Comment, 10)
    session.get(Comment, 11)

    session.articles()

    assert calls_of(search, "search") == [[1, 2]]
    assert calls_of(search, "get_comments") == [[10], [11]]


def test_pages_of_search(
    session: SearchSession,
    search: CommentSearch,
    db: Database,
):
    db.comments.append(make_comment(12, parent_id=1, author_id=1))

    article = session.articles()[0]

    assert [comment.id for comment in article.comments] == [10, 11, 12]
    assert calls_of(search, "search") == [[1, 2], [1, 2]]


def test_explicit_search(session: SearchSession, search: CommentSearch):
    page = session.search(parent_ids=[1])

    assert page == {"ids": [10, 11], "count": 2}
    assert session.search.keys(parent_ids=[1]) == [10, 11]
    assert list(session.search.pages(parent_ids=[1])) == [page]
    assert calls_of(search, "get_comments") == []


def test_explicit_search_models(session: SearchSession, search: CommentSearch):
    search.hits = [11, 10, 11]

    comments = session.find.all()

    assert [comment.id for comment in comments] == [11, 10, 11]
    assert comments[0] is comments[2]
    assert comments[0].author == User(1, "user1")


def test_explicit_search_iterate(
    session: SearchSession,
    search: CommentSearch,
):
    search.hits = [11, 10]

    assert [comment.id for comment in session.find.iterate()] == [11, 10]


def test_explicit_search_one(session: SearchSession, search: CommentSearch):
    search.hits = [10]

    assert session.find.one().id == 10


def test_explicit_search_one_of_many(
    session: SearchSession,
    search: CommentSearch,
):
    search.hits = [10, 11]

    with pytest.raises(OneResultError) as error:
        session.find.one()

    assert error.value.count == 2
    assert calls_of(search, "get_comments") == [[10, 11]]


def test_explicit_search_does_not_complete_collections(
    session: SearchSession,
    search: CommentSearch,
):
    session.search.all(parent_ids=[1])

    session.articles()

    assert calls_of(search, "search") == [[1], [1, 2]]


@pytest.fixture
def references(
    mappers: Registry,
    repository: Repository,
    search: CommentSearch,
) -> ReferenceSession:
    return ReferenceSession(
        mappers, {Repository: repository, CommentSearch: search},
    )


def test_steps_of_chain(references: ReferenceSession, search: CommentSearch):
    references.articles()

    assert search.calls == [
        ("references", 1),
        ("references", 2),
        ("resolve", ["c10", "c11"]),
        ("get_comments", [10, 11]),
    ]


def test_transitions_are_resolved_again(
    references: ReferenceSession,
    search: CommentSearch,
):
    references.articles()

    comments = references.search.all(parent_id=1)

    assert [comment.id for comment in comments] == [10, 11]
    assert calls_of(search, "resolve") == [["c10", "c11"], ["c10", "c11"]]
    assert calls_of(search, "get_comments") == [[10, 11]]


def test_clear_removes_models(
    references: ReferenceSession,
    search: CommentSearch,
):
    references.articles()
    references.identity_map.clear()

    references.search.all(parent_id=1)

    assert len(calls_of(search, "get_comments")) == 2


def test_missing_found_model(session: SearchSession, search: CommentSearch):
    search.hidden = {11}

    with pytest.raises(MissingRelatedError) as error:
        session.articles()

    assert (error.value.model, error.value.value) == (Comment, 11)
    assert session.identity_map.find(Comment, 10) is None


def mappers_with_article_key() -> Registry:
    """Comments of articles are found by a key comments do not have."""
    mappers = Registry()
    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
            "tags": Relationship(Tag, remote.id.in_(local.tag_ids)),
            "comments": Relationship(Comment, local.id == remote.article_id),
        },
    )
    mappers.map_imperatively(
        Comment,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
        },
    )
    mappers.map_imperatively(User)
    mappers.map_imperatively(Tag)
    mappers.configure()
    return mappers


class SingleArticleSession(SearchSources, Session):
    search = select(
        CommentSearch.search_one,
        model=Comment,
        keys=field,
        by={"article_id": single("parent_id")},
    )


class BatchArticleSession(SearchSources, Session):
    search = select(
        CommentSearch.search,
        model=Comment,
        keys=field.ids,
        by={"article_id": batch("parent_ids")},
    )


def test_found_keys_grouped_by_argument(
    repository: Repository,
    search: CommentSearch,
):
    clients = {Repository: repository, CommentSearch: search}
    session = SingleArticleSession(mappers_with_article_key(), clients)

    article = session.articles()[0]

    assert [comment.id for comment in article.comments] == [10, 11]


def test_no_way_to_group(repository: Repository, search: CommentSearch):
    clients = {Repository: repository, CommentSearch: search}
    session = BatchArticleSession(mappers_with_article_key(), clients)

    with pytest.raises(GroupingError) as error:
        session.articles()

    assert error.value.key == "article_id"


@pytest.mark.asyncio
async def test_async_chain(
    mappers: Registry,
    db: Database,
    expected_articles: list[Article],
):
    search = AsyncCommentSearch(db)
    clients = {Repository: Repository(db), AsyncCommentSearch: search}
    session = AsyncSearchSession(mappers, clients)
    search.hits = [11, 10, 11]

    assert await session.articles() == expected_articles
    assert await session.search.keys(parent_ids=[1]) == [10, 11]
    found = await session.find.all()
    assert [comment.id for comment in found] == [11, 10, 11]
    assert [page async for page in session.search.pages(parent_ids=[1])] == [
        {"ids": [10, 11], "count": 2},
    ]


def test_pages_are_read_before_the_next_call(
    session: SearchSession,
    db: Database,
):
    db.comments.append(make_comment(12, parent_id=1, author_id=1))

    assert session.search.keys(parent_ids=[1]) == [10, 11, 12]


def test_passed_page_params_win(session: SearchSession):
    assert session.search.keys(parent_ids=[1], offset=1) == [11]


def test_stop_iteration_of_client_is_raised(
    session: SearchSession,
    search: CommentSearch,
):
    search.error = StopIteration("broken")

    with pytest.raises(StopIteration):
        session.find.all()


class MovedSession(SearchSources, Session):
    search = select(
        CommentSearch.moved,
        model=Comment,
        keys=field.each().id,
        group_by=field.each().parent,
        by={"parent_id": single("parent_id")},
    )


def test_group_by_skips_keys_of_other_values(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = MovedSession(mappers, clients)

    first, second = session.articles()

    assert (first.comments, second.comments) == ([], [])


def test_select_types(session: SearchSession, search: CommentSearch):
    search.hits = [10]
    keys: list[object] = session.search.keys(parent_ids=[1])
    page: dict[str, object] = session.search(parent_ids=[1])
    comments: list[Comment] = session.find.all()
    comment: Comment = session.find.one()

    assert (keys[0], page["ids"], comments) == (10, [10, 11], [comment])


class SharedRefSession(SearchSources, Session):
    search = select(
        CommentSearch.shared_refs,
        model=Comment,
        keys=field,
        by={"parent_id": "parent_ids"},
        resolve_by="external_id",
    )
    resolve = select(
        CommentSearch.resolve_shared,
        model=Comment,
        keys=field.each().id,
        group_by=field.each().ref,
        by={"external_id": "external_ids"},
    )


def test_found_key_of_several_values(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
    db: Database,
):
    db.comments.append(make_comment(12, parent_id=2, author_id=1))
    clients = {Repository: repository, CommentSearch: search}
    session = SharedRefSession(mappers, clients)

    first, second = session.articles()

    # "shared" leads to 10 and 12, "specific" leads to 11
    assert [comment.id for comment in first.comments] == [10, 11]
    assert [comment.id for comment in second.comments] == [12]


def test_keys_of_other_values_do_not_complete_collections(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = MovedSession(mappers, clients)
    first, second = repository.get_articles()

    session.populate(first)
    session.populate(second)

    assert calls_of(search, "moved") == [1, 2]


@pytest.mark.asyncio
async def test_async_iterator_types(db: Database):
    search = AsyncCommentSearch(db)
    clients = {Repository: Repository(db), AsyncCommentSearch: search}
    session = AsyncSearchSession(make_registry(), clients)
    search.hits = [10]
    pages: AsyncIterator[dict[str, object]] = session.search.pages(
        parent_ids=[1],
    )
    comments: AsyncIterator[Comment] = session.find.iterate()

    assert [page["ids"] async for page in pages] == [[10, 11]]
    assert [comment.id async for comment in comments] == [10]


def test_iterator_types(session: SearchSession, search: CommentSearch):
    search.hits = [10]
    pages: Iterator[dict[str, object]] = session.search.pages(parent_ids=[1])
    comments: Iterator[Comment] = session.find.iterate()

    assert [page["ids"] for page in pages] == [[10, 11]]
    assert [comment.id for comment in comments] == [10]


class SmallBatchRefSession(SharedRefSession):
    search = select(
        CommentSearch.shared_refs,
        model=Comment,
        keys=field,
        by={"parent_id": batch("parent_ids", size=1)},
        resolve_by="external_id",
    )


def test_found_keys_of_batches(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
    db: Database,
):
    db.comments.append(make_comment(12, parent_id=2, author_id=1))
    clients = {Repository: repository, CommentSearch: search}
    session = SmallBatchRefSession(mappers, clients)

    first, second = session.articles()

    assert [comment.id for comment in first.comments] == [10, 11]
    assert [comment.id for comment in second.comments] == [12]


class LookupSession(Session):
    users = source(Repository.get_users, model=User, by={"id": "ids"})
    lookup = select(
        CommentSearch.lookup,
        model=Comment,
        keys=field,
        by={"id": "ids"},
        resolve_by="uuid",
    )
    by_uuid = source(
        CommentSearch.get_by_uuid,
        model=Comment,
        by={"uuid": single("uuid")},
    )


class LookupWithSearchSession(LookupSession):
    find = select(CommentSearch.find, model=Comment, keys=field)


def test_model_with_other_primary_key(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = LookupWithSearchSession(mappers, clients)
    search.hits = [10]
    search.shifted = True  # "u10" leads to comment 11

    with pytest.raises(MissingRelatedError) as error:
        session.find.all()

    assert error.value.value == 10
    assert session.get(Comment, 10) is None


class SingleLookupSession(Session):
    users = source(Repository.get_users, model=User, by={"id": "ids"})
    lookup = select(
        CommentSearch.lookup_one,
        model=Comment,
        keys=field,
        by={"id": single("comment_id")},
        resolve_by="uuid",
    )
    by_uuid = source(
        CommentSearch.get_by_uuid,
        model=Comment,
        by={"uuid": single("uuid")},
    )


def test_single_key_resolved_to_other_model(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = SingleLookupSession(mappers, clients)
    search.shifted = True  # "u10" leads to comment 11

    assert session.get(Comment, 10) is None


def test_missing_model_by_select(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = LookupSession(mappers, clients)

    assert session.get(Comment, 404) is None
    assert session.get(Comment, 404) is None
    comment = session.get(Comment, 10)
    assert comment is not None
    assert comment.id == 10
    assert calls_of(search, "lookup") == [[404], [404], [10]]


@dataclass
class Digest:
    """Model with comments of an article."""

    id: int
    article_id: int
    comments: list[Comment] = dataclass_field(default_factory=list)


def digest_mappers() -> Registry:
    mappers = Registry()
    mappers.map_imperatively(
        Digest,
        properties={
            "comments": Relationship(
                Comment, local.article_id == remote.parent_id,
            ),
        },
    )
    mappers.map_imperatively(
        Comment,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
        },
    )
    mappers.map_imperatively(User)
    mappers.configure()
    return mappers


class PublishedSession(Session):
    users = source(Repository.get_users, model=User, by={"id": "ids"})
    search = select(
        CommentSearch.search_published,
        model=Comment,
        keys=field,
        by={"parent_id": "parent_ids"},
    )
    comments = source(
        CommentSearch.get_comments,
        model=Comment,
        by={"id": "ids"},
    )


def test_complete_collections_ignore_defaults(
    repository: Repository,
    search: CommentSearch,
):
    clients = {Repository: repository, CommentSearch: search}
    session = PublishedSession(digest_mappers(), clients)
    session.populate(Digest(1, article_id=1))

    digest = session.populate(Digest(2, article_id=1))

    assert [comment.id for comment in digest.comments] == [10, 11]
    assert calls_of(search, "search_published") == [[1]]


@dataclass
class Note:
    """Model with comments of an article and comments by a reference."""

    id: int
    article_id: int
    ref: str
    comments: list[Comment] = dataclass_field(default_factory=list)
    referenced: list[Comment] = dataclass_field(default_factory=list)


def note_mappers() -> Registry:
    mappers = Registry()
    mappers.map_imperatively(
        Note,
        properties={
            "comments": Relationship(
                Comment, local.article_id == remote.parent_id,
            ),
            "referenced": Relationship(
                Comment, local.ref == remote.external_id,
            ),
        },
    )
    mappers.map_imperatively(
        Comment,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
        },
    )
    mappers.map_imperatively(User)
    mappers.configure()
    return mappers


class NoteSession(Session):
    users = source(Repository.get_users, model=User, by={"id": "ids"})
    search = select(
        CommentSearch.references,
        model=Comment,
        keys=field,
        by={"parent_id": single("parent_id")},
        resolve_by="external_id",
    )
    resolve = select(
        CommentSearch.resolve,
        model=Comment,
        keys=field.each().id,
        group_by=field.each().external_id,
        by={"external_id": "external_ids"},
    )
    comments = source(
        CommentSearch.get_comments,
        model=Comment,
        by={"id": "ids"},
    )


def test_transitions_are_shared_in_operation(
    repository: Repository,
    search: CommentSearch,
):
    clients = {Repository: repository, CommentSearch: search}
    session = NoteSession(note_mappers(), clients)

    note = session.populate(Note(1, article_id=1, ref="c10"))

    assert [comment.id for comment in note.comments] == [10, 11]
    assert [comment.id for comment in note.referenced] == [10]
    assert calls_of(search, "resolve") == [["c10", "c11"]]


@dataclass
class Badge:
    uuid: str
    name: str


@dataclass
class Holder:
    id: int
    badge_uuid: str
    badge: Badge | None = None


class BadgeClient:
    """Badges identified by `uuid`, calls are logged."""

    def __init__(self) -> None:
        self.requested: list[list[str]] = []

    def search(self) -> list[str]:
        return ["b2", "b1"]

    def get_badges(self, uuids: Sequence[str]) -> list[Badge]:
        self.requested.append(list(uuids))
        return [Badge(uuid, f"badge {uuid}") for uuid in uuids]


class BadgeSession(Session):
    find = select(BadgeClient.search, model=Badge, keys=field)
    badges = source(BadgeClient.get_badges, model=Badge, by={"uuid": "uuids"})


def test_other_primary_key():
    mappers = Registry()
    mappers.map_imperatively(
        Holder,
        properties={
            "badge": Relationship(Badge, local.badge_uuid == remote.uuid),
        },
    )
    mappers.map_imperatively(Badge, primary_key="uuid")
    mappers.configure()
    client = BadgeClient()
    session = BadgeSession(mappers, {BadgeClient: client})

    badges = session.find.all()
    holder = session.populate(Holder(1, "b1"))

    assert [badge.uuid for badge in badges] == ["b2", "b1"]
    assert holder.badge is badges[1]
    assert session.get(Badge, "b2") is badges[0]
    assert client.requested == [["b2", "b1"]]
