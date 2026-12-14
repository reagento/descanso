# ruff: noqa: T201
import sys

from .results import RunResults
from .scenario import Scenario
from .timing import BenchmarkClient


def run_baseline(
    client: BenchmarkClient,
    scenarios: tuple[Scenario, ...],
    *,
    label: str,
) -> dict[str, float]:
    supported = []
    for scenario in scenarios:
        try:
            client.warm_up(scenario)
        except Exception as error:  # noqa: BLE001
            print(
                f"Skipping {scenario.name} on {label} ({error!r})",
                file=sys.stderr,
            )
            continue
        supported.append(scenario)
    return {case.name: client.measure(case) for case in supported}


def print_times(times: dict[str, float], reference: str) -> None:
    for name, duration in times.items():
        ratio = duration / times[reference]
        print(f"{name:<16}{duration * 1e6:7.2f} µs/call  {ratio:5.2f}x")


def run_benchmarks(
    clients: dict[str, BenchmarkClient],
    shared: tuple[Scenario, ...],
    *,
    reference: str,
    reference_only: tuple[Scenario, ...] = (),
) -> RunResults:
    primary = clients[reference]
    for scenario in reference_only:
        primary.warm_up(scenario)
    runs = []
    for scenario in shared:
        participants = {
            name: client
            for name, client in clients.items()
            if name not in scenario.exclude_clients
        }
        for client in participants.values():
            client.warm_up(scenario)
        runs.append((scenario, participants))

    shared_results = {}
    for scenario, participants in runs:
        print(f"\n{scenario.name}", flush=True)
        times = {
            name: client.measure(scenario)
            for name, client in participants.items()
        }
        print_times(times, reference)
        shared_results[scenario.name] = times

    extra_results = {}
    if reference_only:
        print(f"\n{reference} only", flush=True)
    for scenario in reference_only:
        duration = primary.measure(scenario)
        print(f"{scenario.name} — {duration * 1e6:.2f} µs/call")
        extra_results[scenario.name] = duration
    return RunResults(reference, shared_results, extra_results)
