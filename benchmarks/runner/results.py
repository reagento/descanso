import json
from collections.abc import Iterable
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from platform import python_version

from .timing import SAMPLES


def get_versions(packages: Iterable[str]) -> dict[str, str]:
    return {
        "Python": python_version(),
        **{package: version(package) for package in packages},
    }


@dataclass(frozen=True)
class RunResults:
    reference: str
    scenarios: dict[str, dict[str, float]]
    reference_only: dict[str, float]

    def write_json(
        self,
        path: Path,
        *,
        versions: dict[str, str],
        **baselines: dict[str, float],
    ) -> None:
        data = {
            "versions": versions,
            "samples": SAMPLES,
            **baselines,
            "scenarios": self.scenarios,
            f"{self.reference}_only": self.reference_only,
        }
        path.write_text(
            json.dumps(data, indent=2, allow_nan=False) + "\n",
            encoding="utf-8",
        )
