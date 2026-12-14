# ruff: noqa: INP001
import json
import sys

from clients.stubs import FakeSession
from runner.baseline import check_baseline_import
from runner.suite import run_baseline
from scenarios.descanso import DESCANSO_ONLY, create_descanso
from scenarios.shared import shared_scenarios

import descanso


def main() -> None:
    check_baseline_import(descanso)
    with FakeSession() as session:
        results = run_baseline(
            create_descanso(session),
            (*shared_scenarios(), *DESCANSO_ONLY),
            label="develop",
        )
    json.dump(results, sys.stdout)


if __name__ == "__main__":
    main()
