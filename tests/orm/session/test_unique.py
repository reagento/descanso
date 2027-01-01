"""Models found by unique keys: an email and a pair of tenant and username.

Every test runs with three ways of loading accounts by pairs (a batch
source, a single source, a select grouped by pairs), without and with
an executor.
"""

import dataclasses
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import Executor, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Protocol

import pytest

from descanso.orm import (
    KeyDeclarationError,
    KeyValueError,
    MissingRelatedError,
    NotUniqueKeyError,
    Registry,
    Relationship,
    Session,
    UniqueKeyConflictError,
    batch,
    field,
    local,
    remote,
    select,
    single,
    source,
)

Pair = tuple[int, str]


@dataclass(frozen=True)
class Account:
    id: int
    email: str | None
    tenant_id: int
    username: str


@dataclass
class Post:
    """Post with an author in a tenant, an editor and reviewers."""

    id: int
    tenant_id: int
    author_name: str | None
    editor_email: str
    reviewer_keys: list[tuple[int, str | None]] = dataclasses.field(
        default_factory=list,
    )
    author: Account | None = None
    editor: Account | None = None
    reviewers: list[Account] = dataclasses.field(default_factory=list)
    namesakes: list[Account] = dataclasses.field(default_factory=list)


@dataclass
class Comment:
    id: int
    post_id: int
    author_id: int
    post: Post | None = None
    author: Account | None = None


def make_mappers() -> Registry:
    mappers = Registry()
    mappers.map_imperatively(
        Post,
        properties={
            "author": Relationship(
                Account,
                local["tenant_id", "author_name"]
                == remote["tenant_id", "username"],
            ),
            "editor": Relationship(
                Account, local.editor_email == remote.email,
            ),
            "reviewers": Relationship(
                Account,
                remote["tenant_id", "username"].in_(local.reviewer_keys),
            ),
            "namesakes": Relationship(
                Account, local.author_name == remote.username,
            ),
        },
    )
    mappers.map_imperatively(
        Comment,
        properties={
            "post": Relationship(Post, local.post_id == remote.id),
            "author": Relationship(Account, local.author_id == remote.id),
        },
    )
    mappers.map_imperatively(
        Account,
        unique_keys=("email", ("tenant_id", "username")),
    )
    mappers.configure()
    return mappers


ALEX = Account(id=1, email="alex@a", tenant_id=7, username="alex")
ALEX_B = Account(id=2, email="alex@b", tenant_id=8, username="alex")
KATE = Account(id=3, email="kate@a", tenant_id=7, username="kate")


def row_pair(row: Account) -> Pair:
    return row.tenant_id, row.username


class Storage:
    """Accounts and posts, requested values are saved by the key name.

    Returned models are copies of the rows, like parsed responses.
    """

    def __init__(self) -> None:
        self.requested: defaultdict[str, list[object]] = defaultdict(list)
        self.pairs: list[list[object]] = [[7, "alex"], [8, "alex"]]
        self.rows = [dataclasses.replace(row) for row in (ALEX, ALEX_B, KATE)]
        self.posts = [
            Post(
                id=10, tenant_id=7, author_name="kate", editor_email="alex@a",
            ),
        ]

    def accounts_by_ids(self, ids: Sequence[int]) -> list[Account]:
        self.requested["ids"].extend(ids)
        return self._copies([row for row in self.rows if row.id in ids])

    def accounts_by_emails(self, emails: Sequence[str]) -> list[Account]:
        self.requested["emails"].extend(emails)
        return self._copies([row for row in self.rows if row.email in emails])

    def accounts_by_pairs(self, pairs: Sequence[Pair]) -> list[Account]:
        self.requested["pairs"].extend(pairs)
        return self._copies([
            row for row in self.rows if row_pair(row) in pairs
        ])

    def account_by_pair(self, pair: Pair) -> list[Account]:
        self.requested["pairs"].append(pair)
        return self._copies([
            row for row in self.rows if row_pair(row) == pair
        ])

    def search_pairs(self, pairs: Sequence[Pair]) -> list[dict[str, object]]:
        """Return IDs of accounts with their pairs as JSON arrays."""
        self.requested["pairs"].extend(pairs)
        return [
            {"pair": list(row_pair(row)), "id": row.id}
            for row in self.rows
            if row_pair(row) in pairs
        ]

    def accounts_by_username(self, username: str) -> list[Account]:
        self.requested["usernames"].append(username)
        return self._copies([
            row for row in self.rows if row.username == username
        ])

    def accounts_like(self, email: str) -> list[Account]:
        """Return accounts of the domain of the email and without email."""
        self.requested["emails"].append(email)
        domain = "@" + email.split("@")[1]
        return self._copies([
            row for row in self.rows
            if row.email is None or row.email.endswith(domain)
        ])

    def ids_by_emails(self, emails: Sequence[str]) -> list[int]:
        """Return IDs of accounts with the emails and without email."""
        self.requested["emails"].extend(emails)
        return [
            row.id for row in self.rows
            if row.email is None or row.email in emails
        ]

    def posts_by_ids(self, ids: Sequence[int]) -> list[Post]:
        self.requested["post ids"].extend(ids)
        posts = [row for row in self.posts if row.id in ids]
        return [dataclasses.replace(row) for row in posts]

    def found_emails(self) -> list[str]:
        return ["alex@a", "kate@a"]

    def found_pairs(self) -> list[list[object]]:
        return self.pairs

    def _copies(self, rows: list[Account]) -> list[Account]:
        return [dataclasses.replace(row) for row in rows]


class StorageSession(Session):
    accounts = source(Storage.accounts_by_ids, model=Account, by={"id": "ids"})
    by_email = source(
        Storage.accounts_by_emails, model=Account, by={"email": "emails"},
    )
    by_username = source(
        Storage.accounts_by_username,
        model=Account,
        by={"username": single("username")},
    )
    posts = source(Storage.posts_by_ids, model=Post, by={"id": "ids"})
    find = select(
        Storage.found_emails, model=Account, keys=field, resolve_by="email",
    )
    find_pairs = select(
        Storage.found_pairs,
        model=Account,
        keys=field,
        resolve_by=("tenant_id", "username"),
    )


class BatchSession(StorageSession):
    by_pair = source(
        Storage.accounts_by_pairs,
        model=Account,
        by={("tenant_id", "username"): batch("pairs")},
    )


class SingleSession(StorageSession):
    by_pair = source(
        Storage.account_by_pair,
        model=Account,
        by={("tenant_id", "username"): single("pair")},
    )


class GroupedSession(StorageSession):
    by_pair = select(
        Storage.search_pairs,
        model=Account,
        keys=field.each().id,
        group_by=field.each().pair,
        by={("tenant_id", "username"): batch("pairs")},
    )


class SessionClass(Protocol):
    def __call__(
        self,
        registry: Registry,
        clients: Mapping[type[Storage], Storage],
        *,
        executor: Executor | None,
    ) -> StorageSession: ...


@pytest.fixture
def storage() -> Storage:
    return Storage()


@pytest.fixture(params=[False, True], ids=["sequential", "executor"])
def executor(
    request: pytest.FixtureRequest,
) -> Iterator[ThreadPoolExecutor | None]:
    if not request.param:
        yield None
        return
    with ThreadPoolExecutor(max_workers=4) as pool:
        yield pool


@pytest.fixture(params=[BatchSession, SingleSession, GroupedSession])
def session(
    request: pytest.FixtureRequest,
    storage: Storage,
    executor: ThreadPoolExecutor | None,
) -> StorageSession:
    session_class: SessionClass = request.param
    return session_class(make_mappers(), {Storage: storage}, executor=executor)


def test_relationships_by_unique_keys(session: StorageSession):
    post = session.populate(
        Post(
            id=1,
            tenant_id=7,
            author_name="alex",
            editor_email="kate@a",
            reviewer_keys=[(8, "alex"), (7, "alex"), (8, "alex")],
        ),
    )

    assert post.author == ALEX
    assert post.editor == KATE
    assert post.reviewers == [ALEX_B, ALEX, ALEX_B]
    assert post.reviewers[0] is post.reviewers[2]
    assert post.namesakes == [ALEX, ALEX_B]


def test_model_is_known_by_every_key(
    session: StorageSession,
    storage: Storage,
):
    account = session.get(Account, 1)

    assert session.get(Account, "alex@a", by="email") is account
    pair_key = ("tenant_id", "username")
    assert session.get(Account, (7, "alex"), by=pair_key) is account
    post = session.populate(
        Post(
            id=1,
            tenant_id=7,
            author_name="alex",
            editor_email="alex@a",
            reviewer_keys=[(7, "alex")],
        ),
    )
    assert post.author is post.editor is post.reviewers[0] is account
    assert storage.requested["emails"] == storage.requested["pairs"] == []


def test_model_by_email_is_known_by_other_keys(
    session: StorageSession,
    storage: Storage,
):
    account = session.get(Account, "alex@a", by="email")

    assert session.get(Account, 1) is account
    pair_key = ("tenant_id", "username")
    assert session.get(Account, (7, "alex"), by=pair_key) is account
    assert storage.requested["ids"] == storage.requested["pairs"] == []


def test_one_request_for_keys_of_one_level(
    session: StorageSession,
    storage: Storage,
):
    # the author and the editor are one account found once
    post = session.populate(
        Post(id=1, tenant_id=7, author_name="kate", editor_email="kate@a"),
    )

    assert post.author is post.editor
    assert len(storage.requested["emails"] + storage.requested["pairs"]) == 1


def test_key_known_from_previous_level(
    session: StorageSession,
    storage: Storage,
):
    # the editor of the post is loaded as the author of the comment
    comment = session.populate(Comment(id=1, post_id=10, author_id=1))

    assert comment.post is not None
    assert comment.post.editor is comment.author
    assert comment.post.author == KATE
    assert storage.requested["emails"] == []


def test_select_by_known_key(session: StorageSession, storage: Storage):
    known = session.get(Account, "kate@a", by="email")

    accounts = session.find.all()

    assert accounts == [ALEX, KATE]
    assert accounts[1] is known
    assert storage.requested["emails"] == ["kate@a", "alex@a"]


def test_select_by_pairs(session: StorageSession, storage: Storage):
    known = session.get(Account, 2)

    accounts = session.find_pairs.all()

    assert session.find_pairs.keys() == [(7, "alex"), (8, "alex")]
    assert accounts == [ALEX, ALEX_B]
    assert accounts[1] is known
    assert storage.requested["pairs"] == [(7, "alex")]


def test_only_missing_pairs_are_requested(
    session: StorageSession,
    storage: Storage,
):
    session.get(Account, (7, "alex"), by=("tenant_id", "username"))

    session.populate(
        Post(
            id=1,
            tenant_id=7,
            author_name=None,
            editor_email="alex@a",
            reviewer_keys=[(7, "alex"), (8, "alex"), (8, "alex")],
        ),
    )

    assert storage.requested["pairs"] == [(7, "alex"), (8, "alex")]


def test_missing_key_is_remembered(session: StorageSession, storage: Storage):
    assert session.get(Account, "nobody@a", by="email") is None
    assert session.get(Account, "nobody@a", by="email") is None

    with pytest.raises(MissingRelatedError):
        session.populate(
            Post(id=1, tenant_id=7, author_name=None, editor_email="nobody@a"),
        )
    assert storage.requested["emails"] == ["nobody@a"]


def test_missing_key_is_found_later(session: StorageSession, storage: Storage):
    session.get(Account, "new@a", by="email")
    storage.rows.append(
        Account(id=4, email="new@a", tenant_id=7, username="new"),
    )

    account = session.accounts.one(ids=[4])

    assert session.get(Account, "new@a", by="email") is account
    assert storage.requested["emails"] == ["new@a"]


def test_clear_forgets_keys(session: StorageSession, storage: Storage):
    session.get(Account, "alex@a", by="email")
    session.get(Account, "nobody@a", by="email")
    session.identity_map.clear()

    session.get(Account, "alex@a", by="email")
    session.get(Account, "nobody@a", by="email")

    assert storage.requested["emails"] == ["alex@a", "nobody@a"] * 2


def test_missing_related_by_pair(session: StorageSession):
    post = Post(id=1, tenant_id=9, author_name="alex", editor_email="alex@a")

    with pytest.raises(MissingRelatedError) as error:
        session.populate(post)

    assert error.value.value == (9, "alex")


def test_null_part_of_pair(session: StorageSession, storage: Storage):
    post = session.populate(
        Post(
            id=1,
            tenant_id=7,
            author_name=None,
            editor_email="alex@a",
            reviewer_keys=[(7, None), (8, "alex")],
        ),
    )

    assert post.author is None
    assert post.reviewers == [ALEX_B]
    assert storage.requested["pairs"] == [(8, "alex")]


def test_get_by_not_unique_key(session: StorageSession):
    with pytest.raises(NotUniqueKeyError):
        session.get(Account, "alex", by="username")


def test_wrong_size_of_pair(session: StorageSession):
    with pytest.raises(KeyValueError):
        session.get(Account, (7, "alex", 1), by=("tenant_id", "username"))


@pytest.mark.parametrize(
    ("other", "key"),
    [
        (
            Account(id=4, email="alex@a", tenant_id=9, username="other"),
            "email",
        ),
        (
            Account(id=4, email="other@a", tenant_id=7, username="alex"),
            ("tenant_id", "username"),
        ),
    ],
    ids=["email", "pair"],
)
def test_conflict_in_response(
    session: StorageSession,
    storage: Storage,
    other: Account,
    key: object,
):
    storage.rows.append(other)

    with pytest.raises(UniqueKeyConflictError) as error:
        session.accounts.all(ids=[1, 4])

    assert (error.value.key, set(error.value.primary_keys)) == (key, {1, 4})
    assert session.identity_map.find(Account, 1) is None
    # keys of the first account are not stored: no conflict with it
    assert session.accounts.one(ids=[4]) == other


def test_conflict_with_cache(session: StorageSession, storage: Storage):
    session.get(Account, 1)
    storage.rows = [
        Account(id=2, email="alex@a", tenant_id=8, username="alex")
        if row.id == 2 else row
        for row in storage.rows
    ]
    post = Post(id=1, tenant_id=8, author_name="alex", editor_email="kate@a")

    with pytest.raises(UniqueKeyConflictError):
        session.populate(post)

    assert post.author is None
    assert session.identity_map.find(Account, 2) is None


class LikeSession(Session):
    accounts = source(
        Storage.accounts_by_ids, model=Account, by={"id": "ids"},
    )
    by_email = source(
        Storage.accounts_like, model=Account, by={"email": single("email")},
    )
    find = select(
        Storage.found_emails, model=Account, keys=field, resolve_by="email",
    )


def test_single_value_with_other_models(storage: Storage):
    # the response has other accounts of the domain too
    session = LikeSession(make_mappers(), {Storage: storage})

    assert session.get(Account, "alex@a", by="email") == ALEX
    assert session.get(Account, "alex@a", by="email") == ALEX
    assert storage.requested["emails"] == ["alex@a"]


def test_value_found_by_previous_call(storage: Storage):
    # accounts of the domain are returned by the first call
    session = LikeSession(make_mappers(), {Storage: storage})

    assert session.find.all() == [ALEX, KATE]
    assert storage.requested["emails"] == ["alex@a"]


def test_single_value_without_model(storage: Storage):
    session = LikeSession(make_mappers(), {Storage: storage})

    assert session.get(Account, "nobody@a", by="email") is None


def test_other_model_without_value(storage: Storage):
    storage.rows.append(
        Account(id=4, email=None, tenant_id=7, username="bob"),
    )
    session = LikeSession(make_mappers(), {Storage: storage})

    assert session.get(Account, "kate@a", by="email") == KATE


class SearchSession(Session):
    accounts = source(
        Storage.accounts_by_ids, model=Account, by={"id": "ids"},
    )
    by_email = select(
        Storage.ids_by_emails,
        model=Account,
        keys=field,
        by={"email": batch("emails")},
    )


def test_missing_value_with_other_model(storage: Storage):
    # the search finds an account without email, it is stored anyway
    storage.rows.append(
        Account(id=4, email=None, tenant_id=7, username="bob"),
    )
    session = SearchSession(make_mappers(), {Storage: storage})

    assert session.get(Account, "nobody@a", by="email") is None
    assert session.get(Account, 4) is not None
    assert storage.requested["ids"] == [4]


def test_select_finds_model_without_value(storage: Storage):
    storage.rows.append(
        Account(id=4, email=None, tenant_id=7, username="bob"),
    )
    session = SearchSession(make_mappers(), {Storage: storage})

    assert session.get(Account, "kate@a", by="email") == KATE


class OneFieldSession(Session):
    accounts = source(
        Storage.accounts_by_ids, model=Account, by={"id": "ids"},
    )
    by_email = source(
        Storage.accounts_by_emails, model=Account, by={("email",): "emails"},
    )


class OneFieldSelectSession(StorageSession):
    find_email = select(
        Storage.found_emails, model=Account, keys=field, resolve_by=("email",),
    )


def test_composite_key_of_one_field_in_by(storage: Storage):
    with pytest.raises(KeyDeclarationError):
        OneFieldSession(make_mappers(), {Storage: storage})


def test_composite_key_of_one_field_in_resolve_by(storage: Storage):
    with pytest.raises(KeyDeclarationError):
        OneFieldSelectSession(make_mappers(), {Storage: storage})


def test_wrong_size_in_response(storage: Storage):
    storage.pairs = [[7, "alex"], [8]]
    session = BatchSession(make_mappers(), {Storage: storage})

    with pytest.raises(KeyValueError) as error:
        session.find_pairs.all()

    assert (error.value.value, error.value.place) == (
        [8], "StorageSession.find_pairs field",
    )


def test_unhashable_item_in_response(storage: Storage):
    storage.pairs = [[7, ["alex"]]]
    session = BatchSession(make_mappers(), {Storage: storage})

    with pytest.raises(KeyValueError):
        session.find_pairs.keys()

