"""Mappers of the test domain over interchangeable sources."""

from dataclasses import dataclass

from descanso.orm.core.declare.mapping import Relationship
from descanso.orm.core.declare.paths import field, local, remote
from descanso.orm.core.declare.registry import Registry
from descanso.orm.core.fetch.loader import Loader
from descanso.orm.core.fetch.response_format import (
    Collection,
    OffsetPagination,
)
from .models import (
    Article,
    Comment,
    Digest,
    Invite,
    Post,
    Review,
    Tag,
    User,
)

TAGS_FORMAT = Collection(field.data.tags)
COMMENTS_FORMAT = OffsetPagination(
    limit=50,
    items=field.data.comments,
    total=field.meta.total,
)


@dataclass(frozen=True)
class Sources:
    """Loaders of related models used by mappers."""

    users: Loader
    users_by_email: Loader
    tags: Loader
    comments: Loader


# one condition shared by relationships of different owners
SHORT_AUTHOR = local.author.id == remote.id


def make_registry(sources: Sources) -> Registry:
    """Return configured mappers loading related models from sources.

    Owners are registered before their targets.
    """
    mappers = Registry()
    mappers.map_imperatively(
        Article,
        properties={
            "author": Relationship(User, local.author_id == remote.id),
            "tags": Relationship(Tag, remote.id.in_(local.tag_ids)),
            "comments": Relationship(
                Comment,
                local.id == remote.parent_id,
            ),
        },
    )
    mappers.map_imperatively(
        Comment,
        loaders={"parent_id": sources.comments},
        properties={"author": Relationship(User, SHORT_AUTHOR)},
    )
    mappers.map_imperatively(
        Digest,
        properties={
            "featured": Relationship(
                Tag,
                remote.id.in_(local.featured.each().id),
            ),
        },
    )
    mappers.map_imperatively(
        Review,
        properties={
            "author": Relationship(User, SHORT_AUTHOR),
            "first_author": Relationship(User, SHORT_AUTHOR),
        },
    )
    mappers.map_imperatively(
        Invite,
        properties={
            "inviter": Relationship(User, local.inviter_id == remote.id),
            "invitees": Relationship(User, local.email == remote.email),
        },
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
        User,
        loaders={"id": sources.users, "email": sources.users_by_email},
    )
    mappers.map_imperatively(Tag, loaders={"id": sources.tags})
    mappers.configure()
    return mappers
