from clients.api import BASE_URL, JSON_CONTENT_TYPE
from clients.descanso import DescansoClient
from clients.stubs import FakeSession
from runner.scenario import Scenario
from runner.timing import BenchmarkClient

DESCANSO_ONLY = (
    Scenario(
        name="Content-Type via kiss-headers",
        call="get_parsed_content_type(42)",
        response_body=b"",
        expected=JSON_CONTENT_TYPE,
    ),
)


def create_descanso(session: FakeSession) -> BenchmarkClient:
    return BenchmarkClient(
        DescansoClient(BASE_URL, session),
        session.set_response,
    )
