import json
from pathlib import Path

import pytest
from benchmarks.report import render_report, write_report


def test_report_from_json(tmp_path: Path) -> None:
    results = tmp_path / "results.json"
    report = tmp_path / "report.md"
    data = {
        "versions": {"Python": "3.14.4", "new-client": "1.2.3"},
        "samples": 7,
        "develop": {
            "Raw header": 3e-6,
            "First": 1.5e-6,
            "Parsed header": 10e-6,
        },
        "scenarios": {
            "Raw header": {"descanso": 3e-6},
            "First": {"descanso": 2e-6, "new-client": 4e-6},
            "New scenario": {"new-client": 6e-6, "descanso": 4e-6},
        },
        "descanso_only": {"Parsed header": 9e-6},
    }
    results.write_text(json.dumps(data), encoding="utf-8")

    write_report(results, report)

    text = report.read_text(encoding="utf-8")
    assert "new-client 1.2.3" in text
    assert "7 samples" in text
    assert "| Scenario | current | develop | new-client |" in text
    assert "| Raw header | 3.00 😐 | 3.00 (1.00×) | — |" in text  # noqa: RUF001
    assert "| First | 2.00 😡 | 1.50 (0.75×) | 4.00 (2.00×) |" in text  # noqa: RUF001
    assert "| New scenario | 4.00 🤔 | — | 6.00 (1.50×) |" in text  # noqa: RUF001
    assert "| descanso only | current | develop |" in text.splitlines()
    assert "| Parsed header | 9.00 😐 | 10.00 (1.11×) |" in text  # noqa: RUF001


@pytest.mark.parametrize(
    ("current", "emoji"),
    [
        (7.9e-6, "😄"),
        (8e-6, "😄"),
        (8.1e-6, "😐"),
        (10e-6, "😐"),
        (11.9e-6, "😐"),
        (12e-6, "😡"),
        (13e-6, "😡"),
    ],
)
def test_current_emoji_compares_only_with_develop(
    current: float,
    emoji: str,
) -> None:
    report = render_report(
        versions={},
        samples=7,
        scenarios={"Query": {"descanso": current, "fast": 1e-6, "slow": 1e-3}},
        descanso_only={},
        develop={"Query": 10e-6},
    )
    row = next(line for line in report.splitlines() if "Query" in line)
    assert row.startswith(f"| Query | {current * 1e6:.2f} {emoji} |")
    assert sum(row.count(icon) for icon in "😄😐😡") == 1


@pytest.mark.parametrize(
    ("name", "seconds"),
    [
        ("Read | header", 1e-6),
        ("Query\n@user", 1e-6),
        ("[link](https://example.org)", 1e-6),
        ("Query", 0),
        ("Query", float("nan")),
    ],
)
def test_invalid_benchmark_result(name: str, seconds: float) -> None:
    with pytest.raises(ValueError, match=r"label|duration"):
        render_report(
            versions={"Python": "3.14.4"},
            samples=7,
            scenarios={name: {"descanso": seconds}},
            descanso_only={},
        )
