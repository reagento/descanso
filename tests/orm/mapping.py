"""Mappers of the test domain and the Adaptix recipe creating models."""

from adaptix import Retort

from descanso.orm import Registry, Relationship, local, remote
from descanso.orm.adaptix import orm_recipe
from .models import Article, Comment, Invite, Post, Review, Tag, User

# one condition shared by relationships of different owners
BY_AUTHOR = local.author_id == remote.id


def make_registry() -> Registry:
    """Return configured mappers, owners are registered before targets."""
    mappers = Registry()
    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, BY_AUTHOR),
            "tags": Relationship(Tag, remote.id.in_(local.tag_ids)),
            "comments": Relationship(Comment, local.id == remote.parent_id),
        },
    )
    mappers.map_imperatively(
        Comment,
        properties={"author": Relationship(User, BY_AUTHOR)},
    )
    mappers.map_imperatively(
        Post,
        properties={
            "metadata.author": Relationship(
                User,
                local.metadata.author_id == remote.id,
            ),
        },
    )
    mappers.map_imperatively(
        Review,
        properties={
            "author": Relationship(User, BY_AUTHOR),
            "first_author": Relationship(User, BY_AUTHOR),
        },
    )
    mappers.map_imperatively(
        Invite,
        properties={
            "inviter": Relationship(User, local.inviter_id == remote.id),
            "invitees": Relationship(User, local.email == remote.email),
        },
    )
    mappers.map_imperatively(User)
    mappers.map_imperatively(Tag)
    mappers.configure()
    return mappers


retort = Retort(recipe=orm_recipe(make_registry()))
