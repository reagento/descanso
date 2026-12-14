from collections.abc import Callable
from dataclasses import dataclass
from statistics import median
from timeit import Timer

from .scenario import Scenario

SAMPLES = 21


def check_response(result: object, scenario: Scenario) -> None:
    if scenario.model_values is not None:
        result = scenario.model_values(result)
    if result != scenario.expected:
        message = f"Unexpected response for {scenario.name}: {result!r}"
        raise RuntimeError(message)


@dataclass(frozen=True)
class BenchmarkClient:
    client: object
    set_response: Callable[[bytes], None]
    raw_response: bool = False
    model_client: object | None = None

    def _timer(self, scenario: Scenario, *, check: bool) -> Timer:
        self.set_response(scenario.response_body)
        client = self.client
        if scenario.model_values is not None and self.model_client is not None:
            client = self.model_client
        call = scenario.call
        if self.raw_response and scenario.response_call:
            call = scenario.response_call
        statement = f"client.{call}"
        if check:
            statement = f"check_response({statement}, scenario)"
        return Timer(
            statement,
            setup=f"client = benchmark_client\n{scenario.setup}",
            globals={
                "benchmark_client": client,
                "check_response": check_response,
                "scenario": scenario,
            },
        )

    def warm_up(self, scenario: Scenario) -> None:
        self._timer(scenario, check=True).timeit(number=1)

    def measure(self, scenario: Scenario) -> float:
        timer = self._timer(scenario, check=False)
        calls, _ = timer.autorange()
        return median(timer.repeat(repeat=SAMPLES, number=calls)) / calls
