"""Calls of Descanso client methods through sessions."""

import asyncio
from collections.abc import Sequence

import pytest

from descanso.fields import (
    EXTRA_RESPONSE_TYPE,
    FieldDestination,
    FieldIn,
    FieldOut,
)
from descanso.method_spec import MethodSpec
from descanso.orm import (
    AsyncMethodError,
    AsyncSession,
    ClientNotFoundError,
    Registry,
    Session,
    SyncMethodError,
)
from descanso.request import HttpRequest
from descanso.response import BaseResponseTransformer, HttpResponse
from descanso.transformers.request import Extra
from ..database import Database
from ..models import (
    Digest,
    Post,
    PostMetadata,
    Tag,
    TagList,
    TagsResponse,
    User,
)
from ..rows import make_user
from .clients import AsyncApi, SyncApi
from .connections import async_api, make_sync_session, sync_api


def test_unmapped_method(session: Session):
    assert session[SyncApi].count_users() == 3


def test_direct_call_keeps_container(db: Database):
    client = sync_api(db)

    assert client.get_tags(ids=[1]) == TagsResponse(TagList([Tag(1, "tag1")]))


def test_parameter_named_as_resolver_parameter(session: Session):
    articles = session[SyncApi].search_articles(method="web")

    assert [article.id for article in articles] == [1, 2]


def test_calls_share_models(session: Session, db: Database):
    first = session[SyncApi].get_articles()
    second = session[SyncApi].get_articles()

    assert first[0] is second[0]
    assert db.calls == {"articles": 2, "users": 2, "tags": 1, "comments": 1}


def test_sessions_are_isolated(db: Database, mappers: Registry):
    first, second = (make_sync_session(db, mappers) for _ in range(2))

    article = first[SyncApi].get_articles()[0]

    assert article == second[SyncApi].get_articles()[0]
    assert article is not second[SyncApi].get_articles()[0]


def test_get(session: Session, db: Database):
    articles = session[SyncApi].get_articles()

    assert session.get(User, 1) is articles[0].author
    assert db.calls["users"] == 2


def test_get_requests_unknown(session: Session, db: Database):
    assert session.get(User, 3) == User(3, "user3")
    assert session.get(User, 3) is session.get(User, 3)
    assert db.calls == {"users": 1}


def test_get_missing(session: Session):
    assert session.get(User, 100) is None


def test_clear(session: Session, db: Database):
    session[SyncApi].get_articles()
    session.identity_map.clear()
    session[SyncApi].get_articles()

    assert db.calls["users"] == 4


@pytest.mark.asyncio
async def test_get_async(async_session: AsyncSession):
    articles = await async_session[AsyncApi].get_articles()

    assert await async_session.get(User, 1) is articles[0].author


@pytest.mark.asyncio
async def test_concurrent_calls(async_session: AsyncSession):
    first, second = await asyncio.gather(
        async_session[AsyncApi].get_articles(),
        async_session[AsyncApi].get_articles(),
    )

    assert first == second
    assert await async_session.get(User, 1) in (
        first[0].author,
        second[0].author,
    )


def test_async_client_of_sync_session(db: Database, mappers: Registry):
    session = Session(mappers, {AsyncApi: async_api(db)})

    with pytest.raises(AsyncMethodError):
        _ = session[AsyncApi].get_articles()


def test_sync_client_of_async_session(db: Database, mappers: Registry):
    session = AsyncSession(mappers, {SyncApi: sync_api(db)})

    with pytest.raises(SyncMethodError):
        _ = session[SyncApi].get_articles


class Connection:
    """Object which is not a method but has methods named as such."""

    def prepare(self) -> None: ...

    async def prepare_async(self) -> None: ...


class Holder:
    def __init__(self) -> None:
        self.connection = Connection()


def test_attributes_are_taken_as_is(mappers: Registry):
    holder = Holder()

    sync_connection = Session(mappers, {Holder: holder})[Holder].connection
    async_connection = AsyncSession(mappers, {Holder: holder})[
        Holder
    ].connection

    assert sync_connection is holder.connection
    assert async_connection is holder.connection


def test_unregistered_client(session: Session):
    with pytest.raises(ClientNotFoundError) as error:
        session[AsyncApi]

    assert error.value.client is AsyncApi


class UpperTitles(BaseResponseTransformer):
    """Client transformer working with decoded data."""

    def transform_response(
        self,
        spec: MethodSpec,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
        request: HttpRequest,
        response: HttpResponse,
    ) -> HttpResponse:
        if spec.name == "get_articles":
            response.body = [
                {**article, "title": article["title"].upper()}
                for article in response.body
            ]
        return response


def test_client_transformer_sees_decoded_data(
    db: Database,
    mappers: Registry,
):
    session = make_sync_session(db, mappers, [UpperTitles()])

    result = session[SyncApi].get_articles()

    assert result[0].title == "ARTICLE1"
    assert result[0].author == User(1, "user1")


class QueryResponseType(Extra):
    """Chooses the response type only for requests with query parameters."""

    def transform_request(
        self,
        spec: MethodSpec,
        request: HttpRequest,
        fields_in: Sequence[FieldIn],
        fields_out: Sequence[FieldOut],
        data: dict[str, object],
    ) -> HttpRequest:
        if any(field.dest is FieldDestination.QUERY for field in fields_out):
            return super().transform_request(
                spec, request, fields_in, fields_out, data,
            )
        return request


def test_response_type_override(session: Session, db: Database):
    db.digest = {"id": 1, "featured": [{"id": 3}]}

    assert session[SyncApi].get_digest_as(response_type=dict) == db.digest
    assert db.calls == {"digest": 1}


def test_response_type_override_to_mapped_model(
    session: Session,
    db: Database,
):
    db.digest = {"id": 1, "metadata": {"author_id": 2, "language": "ru"}}

    result = session[SyncApi].get_digest_as(response_type=Post)

    assert result == Post(1, PostMetadata("ru", User(2, "user2")))


def test_unmapped_annotation_overridden_to_mapped_model(
    session: Session,
    db: Database,
):
    db.digest = {"id": 1, "metadata": {"author_id": 2, "language": "ru"}}

    result = session[SyncApi].get_digest_like(response_type=Post)

    assert isinstance(result, Post)
    assert result == Post(1, PostMetadata("ru", User(2, "user2")))
    assert session.get(User, 2) is result.metadata.author


def test_client_response_type_override(db: Database, mappers: Registry):
    db.digest = {"id": 1, "featured": [{"id": 3}]}
    override = Extra(EXTRA_RESPONSE_TYPE, lambda: dict)
    session = make_sync_session(db, mappers, [override])

    assert session[SyncApi].get_digest() == db.digest


def test_conditional_client_response_type_override(
    db: Database,
    mappers: Registry,
):
    db.digest = {"id": 1, "featured": [{"id": 3}]}
    query_override = QueryResponseType(EXTRA_RESPONSE_TYPE, lambda: list)
    session = make_sync_session(db, mappers, [query_override])

    assert session[SyncApi].get_users(ids=[1]) == [make_user(1)]
    assert session[SyncApi].get_digest() == Digest(1, [Tag(3, "tag3")])

