"""HTTP API over the in-memory database."""

import json
from collections.abc import Callable

from httpx import QueryParams, Request, Response

from ..database import Database, DatabaseError


class FakeServer:
    """Translates REST and JSON-RPC requests into database calls."""

    def __init__(self, db: Database) -> None:
        self._db = db
        self.rpc_params: list[object] = []
        self._routes: dict[str, Callable[[QueryParams], object]] = {
            "articles": self._articles,
            "articles/page": self._article_page,
            "users": self._users,
            "tags": self._tags,
            "comments": self._comments,
            "digest": lambda params: db.get_digest(),
            "users/count": lambda params: db.count_users(),
        }

    def handle(self, request: Request) -> Response:
        """Answer 503 while `unavailable` of the database has the path."""
        path = request.url.path.strip("/")
        if self._db.unavailable[path]:
            self._db.unavailable[path] -= 1
            self._db.calls[f"{path} unavailable"] += 1
            return Response(503)
        try:
            if path == "rpc":
                body = self._rpc(json.loads(request.content))
            else:
                body = self._routes[path](request.url.params)
        except DatabaseError:
            return Response(500)
        return Response(200, content=json.dumps(body))

    def _rpc(self, call: dict[str, object]) -> object:
        params = call["params"]
        self.rpc_params.append(params)
        if isinstance(params, dict):
            result = self._search(**params)
        else:
            assert isinstance(params, list)
            result = self._db.get_users(params)
        return {"jsonrpc": "2.0", "id": call["id"], "result": result}

    def _search(self, ids: list[int], offset: int, limit: int) -> object:
        users = self._db.get_users(ids)
        return {"results": users[offset:offset + limit], "count": len(users)}

    def _articles(self, params: QueryParams) -> object:
        return self._db.get_articles(*_page(params))

    def _article_page(self, params: QueryParams) -> object:
        return self._db.get_article_page(*_page(params))

    def _users(self, params: QueryParams) -> object:
        return self._db.get_users(_ids(params, "ids"))

    def _tags(self, params: QueryParams) -> object:
        return self._db.get_tags(_ids(params, "ids"))

    def _comments(self, params: QueryParams) -> object:
        parent_ids = _ids(params, "parent_ids")
        return self._db.get_comments(parent_ids, *_page(params))


def _page(params: QueryParams) -> tuple[int, int]:
    return int(params["offset"]), int(params["limit"])


def _ids(params: QueryParams, name: str) -> list[int]:
    return [int(value) for value in params.get_list(name)]
