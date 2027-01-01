from clients.api import BASE_URL, JSON_CONTENT_TYPE
from clients.descanso import DescansoClient
from clients.stubs import FakeSession
from runner.scenario import Scenario
from runner.timing import BenchmarkClient

ARTICLES = 1000

# Setups replace the client: ORM scenarios use a session directly and
# prepare model loaders by the first call. The import fails on revisions
# without descanso.orm, so these scenarios are skipped there.
ORM_SETUP = (
    "from clients.orm import OrmBenchmark\n"
    f"client = OrmBenchmark({ARTICLES})\n"
    "client.resolve_cold()"
)
ASYNC_ORM_SETUP = (
    "from clients.orm import AsyncOrmBenchmark\n"
    f"client = AsyncOrmBenchmark({ARTICLES})\n"
    "client.resolve_cold()"
)
# Tags and comments of every article created by clients/orm.py
LOADED_ARTICLES = (ARTICLES, "User", 10, 3)


def describe_articles(result: object) -> object:
    """Describe loaded articles by their number and the first article."""
    if not isinstance(result, list) or not result:
        return result
    first = vars(result[0])
    return (
        len(result),
        type(first["author"]).__name__,
        len(first["tags"]),
        len(first["comments"]),
    )


DESCANSO_ONLY = (
    Scenario(
        name="Content-Type via kiss-headers",
        call="get_parsed_content_type(42)",
        response_body=b"",
        expected=JSON_CONTENT_TYPE,
    ),
    Scenario(
        name=f"ORM, {ARTICLES} articles, cold cache",
        call="resolve_cold()",
        response_body=b"",
        expected=LOADED_ARTICLES,
        setup=ORM_SETUP,
        model_values=describe_articles,
    ),
    Scenario(
        name=f"ORM, {ARTICLES} articles, warm cache",
        call="resolve_warm()",
        response_body=b"",
        expected=LOADED_ARTICLES,
        setup=ORM_SETUP,
        model_values=describe_articles,
    ),
    Scenario(
        name=f"ORM, {ARTICLES} articles, async, cold cache",
        call="resolve_cold()",
        response_body=b"",
        expected=LOADED_ARTICLES,
        setup=ASYNC_ORM_SETUP,
        model_values=describe_articles,
    ),
)


def create_descanso(session: FakeSession) -> BenchmarkClient:
    return BenchmarkClient(
        DescansoClient(BASE_URL, session),
        session.set_response,
    )
