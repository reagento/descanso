from clients.api import BASE_URL
from clients.apiroute import ApiRouteClient
from clients.dataclass_rest import DataclassModelClient, DataclassRestClient
from clients.pydantic_client import PydanticClient
from clients.stubs import FakeHttpxClient, FakeSession
from clients.uplink import UplinkClient
from runner.timing import BenchmarkClient

from .descanso import create_descanso

PACKAGES = (
    "descanso",
    "dataclass-rest",
    "uplink",
    "apiroute",
    "pydantic-client",
    "adaptix",
    "pydantic",
    "requests",
    "httpx",
    "kiss-headers",
)


def create_clients(
    session: FakeSession,
    httpx_session: FakeHttpxClient,
) -> dict[str, BenchmarkClient]:
    return {
        "descanso": create_descanso(session),
        "dataclass-rest": BenchmarkClient(
            DataclassRestClient(BASE_URL, session),
            session.set_response,
            model_client=DataclassModelClient(BASE_URL, session),
        ),
        "uplink": BenchmarkClient(
            UplinkClient(base_url=BASE_URL, client=session),
            session.set_response,
            raw_response=True,
        ),
        "apiroute": BenchmarkClient(
            ApiRouteClient(BASE_URL, httpx_session),
            httpx_session.set_response,
            raw_response=True,
        ),
        "pydantic-client": BenchmarkClient(
            PydanticClient(BASE_URL, session=session),
            session.set_response,
        ),
    }
