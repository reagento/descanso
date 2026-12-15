from collections.abc import Callable
from dataclasses import dataclass
from json import dumps


@dataclass(frozen=True)
class Scenario:
    name: str
    call: str
    response_body: bytes
    expected: object
    response_call: str | None = None
    setup: str = ""
    exclude_clients: tuple[str, ...] = ()
    model_values: Callable[[object], object] | None = None


def json_scenario(
    *,
    name: str,
    call: str,
    expected: object,
    setup: str = "",
) -> Scenario:
    return Scenario(
        name=name,
        call=call,
        response_body=dumps(expected, separators=(",", ":")).encode(),
        expected=expected,
        setup=setup,
    )
