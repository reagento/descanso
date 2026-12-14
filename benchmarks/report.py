# ruff: noqa: INP001
import json
import re
import sys
from math import isfinite
from pathlib import Path

CHANGE_THRESHOLD = 0.20


def check_label(label: str) -> None:
    # Labels from fork PRs are inserted into Markdown as plain text.
    if not re.fullmatch(r"[\w][\w ,()+/-]*", label):
        message = "Invalid benchmark label"
        raise ValueError(message)


def format_versions(versions: dict[str, str]) -> str:
    parts = []
    for package, version in versions.items():
        check_label(package)
        if not re.fullmatch(r"[0-9][\w.+!-]*", version):
            message = "Invalid package version"
            raise ValueError(message)
        parts.append(f"{package} {version}")
    return ", ".join(parts)


def check_duration(seconds: float) -> None:
    if (
        type(seconds) not in (int, float)
        or seconds <= 0
        or not isfinite(seconds * 1e6)
    ):
        message = "Expected a positive, finite duration"
        raise ValueError(message)


def comparison_emoji(current: float, baseline: float | None) -> str:
    if baseline is None:
        return "🤔"
    # Avoid floating-point noise at exactly ±20%.
    change = round(current / baseline - 1, 12)
    if change <= -CHANGE_THRESHOLD:
        return "😄"
    if change >= CHANGE_THRESHOLD:
        return "😡"
    return "😐"


def format_comparison(duration: float | None, current: float) -> str:
    if duration is None:
        return "—"
    return f"{duration * 1e6:.2f} ({duration / current:.2f}×)"  # noqa: RUF001


def format_row(
    scenario: str,
    times: dict[str, float],
    others: list[str],
    develop: dict[str, float] | None,
) -> str:
    current = times["descanso"]
    cells = [f"{current * 1e6:.2f}"]
    if develop is not None:
        baseline = develop.get(scenario)
        cells[0] += f" {comparison_emoji(current, baseline)}"
        cells.append(format_comparison(baseline, current))
    cells.extend(
        format_comparison(times.get(name), current) for name in others
    )
    return f"| {scenario} | {' | '.join(cells)} |"


def format_table(
    scenarios: dict[str, dict[str, float]],
    develop: dict[str, float] | None,
    *,
    heading: str = "Scenario",
) -> str:
    if not scenarios:
        message = "Missing benchmark scenarios"
        raise ValueError(message)
    clients = dict.fromkeys(
        name for times in scenarios.values() for name in times
    )
    others = [name for name in clients if name != "descanso"]
    for client in others:
        check_label(client)
    columns = ["current", "develop"] if develop is not None else ["descanso"]
    columns.extend(others)
    lines = [
        f"| {heading} | {' | '.join(columns)} |",
        "| --- |" + " ---: |" * len(columns),
    ]
    for scenario, times in scenarios.items():
        check_label(scenario)
        if "descanso" not in times:
            message = "Missing descanso baseline"
            raise ValueError(message)
        for seconds in times.values():
            check_duration(seconds)
        lines.append(format_row(scenario, times, others, develop))
    return "\n".join(lines)


def render_report(
    versions: dict[str, str],
    samples: int,
    scenarios: dict[str, dict[str, float]],
    descanso_only: dict[str, float],
    develop: dict[str, float] | None = None,
) -> str:
    if type(samples) is not int or samples < 1:
        message = "Expected a positive sample count"
        raise ValueError(message)
    if develop is not None:
        for seconds in develop.values():
            check_duration(seconds)
    sections = [
        f"### REST clients · median µs/call · {samples} samples",
        format_table(scenarios, develop),
    ]
    if descanso_only:
        rows = {
            name: {"descanso": seconds}
            for name, seconds in descanso_only.items()
        }
        sections.append(format_table(rows, develop, heading="descanso only"))
    if versions:
        sections += [
            "<details><summary>Versions</summary>",
            format_versions(versions),
            "</details>",
        ]
    return "\n\n".join(sections) + "\n"


def write_report(results_path: Path, report_path: Path) -> None:
    data = json.loads(results_path.read_text(encoding="utf-8"))
    report_path.write_text(render_report(**data), encoding="utf-8")


if __name__ == "__main__":
    write_report(Path(sys.argv[1]), Path(sys.argv[2]))
