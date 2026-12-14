# ruff: noqa: INP001, T201
import os
from pathlib import Path

from clients.stubs import FakeHttpxClient, FakeSession
from report import format_versions, write_report
from runner.baseline import measure_revision
from runner.results import get_versions
from runner.suite import run_benchmarks
from scenarios.comparison import PACKAGES, create_clients
from scenarios.descanso import DESCANSO_ONLY
from scenarios.shared import shared_scenarios

BENCHMARKS = Path(__file__).resolve().parent


def main() -> None:
    versions = get_versions(PACKAGES)
    print(format_versions(versions))
    ref = os.environ.get("BENCHMARK_BASE", "origin/develop")
    print(f"Measuring descanso on {ref}", flush=True)
    develop = measure_revision(
        ref,
        package="descanso",
        script=BENCHMARKS / "develop.py",
    )
    with FakeSession() as session, FakeHttpxClient() as httpx_session:
        results = run_benchmarks(
            create_clients(session, httpx_session),
            shared_scenarios(),
            reference="descanso",
            reference_only=DESCANSO_ONLY,
        )

    results_path = BENCHMARKS / "results.json"
    results.write_json(results_path, versions=versions, develop=develop)
    write_report(results_path, BENCHMARKS / "report.md")


if __name__ == "__main__":
    main()
