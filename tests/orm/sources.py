"""Sessions declaring sources over the repository."""

from descanso.orm import (
    AsyncSession,
    OffsetPagination,
    Session,
    batch,
    field,
    source,
)
from .models import Article, Comment, Tag, User
from .repository import AsyncRepository, Repository

ARTICLE_PAGES = OffsetPagination(limit=2, total=field.count)
COMMENT_PAGES = OffsetPagination(limit=50, total=field.meta.total)


class RepositorySources:
    """Sources shared by sync and async sessions."""

    articles = source(Repository.get_articles, model=Article)
    article_pages = source(
        Repository.get_article_page,
        model=Article,
        path=field.results,
        pagination=ARTICLE_PAGES,
    )
    users = source(
        Repository.get_users,
        model=User,
        by={"id": batch("ids", size=100)},
    )
    users_by_email = source(
        Repository.get_users_by_email,
        model=User,
        by={"email": "emails"},
    )
    tags = source(
        Repository.get_tags,
        model=Tag,
        path=field.data.tags,
        by={"id": batch("ids", size=500)},
    )
    comments = source(
        Repository.get_comments,
        model=Comment,
        path=field.data.comments,
        by={"parent_id": batch("parent_ids", size=20)},
        pagination=COMMENT_PAGES,
    )


class RepositorySession(RepositorySources, Session):
    pass


class AsyncRepositorySession(RepositorySources, AsyncSession):
    async_articles = source(AsyncRepository.get_articles_async, model=Article)
