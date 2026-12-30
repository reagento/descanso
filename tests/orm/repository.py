"""Client of the in-memory database returning models."""

from collections.abc import Sequence

from .database import Database
from .mapping import retort
from .models import (
    Article,
    ArticlePage,
    CommentsPage,
    TagsResponse,
    User,
)


class Repository:
    """Plain Python client, calls are counted by the database."""

    def __init__(self, db: Database) -> None:
        self.db = db

    def get_articles(self, offset: int = 0, limit: int = 2) -> list[Article]:
        return retort.load(self.db.get_articles(offset, limit), list[Article])

    def get_article_page(
        self,
        offset: int = 0,
        limit: int = 2,
    ) -> ArticlePage:
        page = self.db.get_article_page(offset, limit)
        return retort.load(page, ArticlePage)

    def get_users(self, ids: Sequence[int]) -> list[User]:
        return retort.load(self.db.get_users(ids), list[User])

    def get_users_by_email(self, emails: Sequence[str]) -> list[User]:
        return retort.load(self.db.get_users_by_email(emails), list[User])

    def get_tags(self, ids: Sequence[int]) -> TagsResponse:
        return retort.load(self.db.get_tags(ids), TagsResponse)

    def get_comments(
        self,
        parent_ids: Sequence[int],
        offset: int = 0,
        limit: int = 50,
    ) -> CommentsPage:
        page = self.db.get_comments(parent_ids, offset, limit)
        return retort.load(page, CommentsPage)


class AsyncRepository(Repository):
    """Async version of a method of the repository."""

    async def get_articles_async(
        self,
        offset: int = 0,
        limit: int = 2,
    ) -> list[Article]:
        return self.get_articles(offset, limit)
