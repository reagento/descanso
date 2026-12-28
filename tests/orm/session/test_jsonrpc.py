"""JSON-RPC methods as roots and sources of relationships."""

from descanso.orm import Session, loader
from ..database import Database
from ..mapping import COMMENTS_FORMAT, TAGS_FORMAT, Sources, make_registry
from ..models import User
from ..store import Store
from .clients import Api, Directory, SyncApi
from .connections import directory, sync_api


def test_jsonrpc_root(session: Session, db: Database):
    assert session[Directory].get_users(body=[2]) == [User(2, "user2")]
    assert db.calls == {"users": 1}


def test_jsonrpc_source(db: Database):
    mappers = make_registry(Sources(
        users=loader(Directory.get_users, "body"),
        users_by_email=loader(Store.get_users_by_email, "emails"),
        tags=loader(Api.get_tags, "ids", result=TAGS_FORMAT),
        comments=loader(
            Api.get_comments,
            "parent_ids",
            result=COMMENTS_FORMAT,
        ),
    ))
    session = Session(
        mappers,
        {SyncApi: sync_api(db), Directory: directory(db)},
    )

    articles = session[SyncApi].get_articles()

    assert articles[0].author is session.get(User, 1)
    assert db.calls == {"articles": 1, "users": 2, "tags": 1, "comments": 1}
