"""Chains of selects loading comments of articles."""

from collections.abc import AsyncIterator, Callable, Iterator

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


def test_complete_collections_are_reused(
    session: SearchSession,
    search: CommentSearch,
):
    session.articles()
    session.articles()

    assert calls_of(search, "search") == [[1, 2]]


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


def test_transitions_are_reused(
    references: ReferenceSession,
    search: CommentSearch,
):
    references.articles()

    comments = references.search.all(parent_id=1)

    assert [comment.id for comment in comments] == [10, 11]
    assert calls_of(search, "resolve") == [["c10", "c11"]]


def test_clear_removes_transitions(
    references: ReferenceSession,
    search: CommentSearch,
):
    references.articles()
    references.identity_map.clear()

    references.search.all(parent_id=1)

    assert len(calls_of(search, "resolve")) == 2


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


def test_group_by_argument(repository: Repository, search: CommentSearch):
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


def test_client_errors_are_raised(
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


class TwoRefsSession(SearchSession):
    external = select(
        CommentSearch.find,
        model=Comment,
        keys=field,
        resolve_by="external_id",
    )
    legacy = select(
        CommentSearch.find,
        model=Comment,
        keys=field,
        resolve_by="legacy_id",
    )
    refs = select(
        CommentSearch.resolve_refs,
        model=Comment,
        keys=field.each().id,
        group_by=field.each().ref,
        by={"external_id": "external_ids", "legacy_id": "legacy_ids"},
    )


def test_transitions_of_different_keys(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = TwoRefsSession(mappers, clients)
    search.hits = [7]

    external = session.external.one()
    legacy = session.legacy.one()

    assert (external.id, legacy.id) == (10, 11)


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


def test_unrequested_groups_are_not_cached(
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


class BuiltRefsSession(SearchSession):
    external = select(
        CommentSearch.find,
        model=Comment,
        keys=field,
        resolve_by="external_id",
    )
    refs = select(
        CommentSearch.resolve_refs,
        model=Comment,
        keys=field.each().id,
        group_by=field.each().ref,
        by={"external_id": "ids"},
        build_kwargs=lambda ids: {"external_ids": ids},
    )


def test_built_transitions_are_not_shared(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = BuiltRefsSession(mappers, clients)
    search.hits = [7]

    session.external.all()
    session.external.all()

    assert len(calls_of(search, "resolve_refs")) == 2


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


class BuiltSearchSession(SearchSources, Session):
    search = select(
        CommentSearch.search,
        model=Comment,
        keys=field.ids,
        by={"parent_id": "ids"},
        build_kwargs=lambda ids: {"parent_ids": ids},
    )


def test_built_collections_are_not_shared(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = BuiltSearchSession(mappers, clients)

    session.articles()

    cache = session.identity_map
    assert cache.find_collection(Comment, "parent_id", 1) is None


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


def test_missing_model_by_select(
    repository: Repository,
    search: CommentSearch,
    mappers: Registry,
):
    clients = {Repository: repository, CommentSearch: search}
    session = LookupSession(mappers, clients)

    assert session.get(Comment, 404) is None
    assert session.get(Comment, 404) is None
    assert session.get(Comment, 10).id == 10  # type: ignore[union-attr]
    assert calls_of(search, "lookup") == [[404], [10]]
