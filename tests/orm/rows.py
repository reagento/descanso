"""Raw rows of the test domain as returned by sources."""

from collections.abc import Sequence


def make_user(user_id: int) -> dict[str, object]:
    return {
        "id": user_id,
        "name": f"user{user_id}",
        "email": f"user{user_id}@test",
    }


def make_tag(tag_id: int) -> dict[str, object]:
    return {"id": tag_id, "name": f"tag{tag_id}"}


def make_article(
    article_id: int,
    author_id: int = 1,
    tag_ids: Sequence[int] = (),
) -> dict[str, object]:
    return {
        "id": article_id,
        "title": f"article{article_id}",
        "author_id": author_id,
        "tag_ids": list(tag_ids),
    }


def make_comment(
    comment_id: int,
    parent_id: int,
    author_id: int,
) -> dict[str, object]:
    return {
        "id": comment_id,
        "parent_id": parent_id,
        "text": f"comment{comment_id}",
        "author": {"id": author_id},
    }
