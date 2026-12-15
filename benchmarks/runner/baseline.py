import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType


def measure_revision(
    ref: str,
    *,
    package: str,
    script: Path,
) -> dict[str, float]:
    # Keep the scenarios and installed dependencies from the current checkout.
    # Only the package under test comes from the requested revision.
    script = script.resolve()
    with TemporaryDirectory() as temp:
        archive = Path(temp) / "baseline.zip"
        subprocess.run(  # noqa: S603
            [  # noqa: S607
                "git",
                "archive",
                "--format=zip",
                f"--output={archive}",
                "--",
                f"{ref}:src",
                package,
            ],
            cwd=script.parent.parent,
            check=True,
        )
        result = subprocess.check_output(  # noqa: S603
            [sys.executable, script],
            cwd=script.parent,
            env={**os.environ, "PYTHONPATH": str(archive)},
        )
    return json.loads(result)


def check_baseline_import(package: ModuleType) -> None:
    archive = os.environ.get("PYTHONPATH")
    if not (
        archive
        and Path(archive).is_file()
        and package.__file__
        and Path(package.__file__).is_relative_to(archive)
    ):
        message = f"Expected {package.__name__} from the baseline archive"
        raise RuntimeError(message)
