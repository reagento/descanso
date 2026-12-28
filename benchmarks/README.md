# REST client benchmark

This benchmark compares synchronous GET calls in descanso and four other
Python clients. Fake HTTP sessions keep network I/O out of the measurements.

## Run locally

Activate a virtual environment and run these commands from the repository root.

```sh
python -m pip install -e . -r benchmarks/requirements.txt
python benchmarks/main.py
```

The default baseline is your local `origin/develop`. Run `git fetch origin develop`
to refresh it or set `BENCHMARK_BASE` to a specific commit. Both revisions
use the same Python environment and scenarios.

The run saves `benchmarks/results.json` and `benchmarks/report.md`.
You can rebuild the report without repeating the measurements.

```sh
python benchmarks/report.py benchmarks/results.json benchmarks/report.md
```

For PRs into `develop`, [CI](../.github/workflows/benchmark.yml) compares
against the PR's base commit. The [publisher](../.github/workflows/benchmark-comment.yml)
renders the JSON with [report.py](report.py) from `develop` and updates one PR comment.

## Read the report

Times are medians across 21 samples, in microseconds per call. **Lower is better.**
`current` is your checkout of descanso. A ratio of `2.00×` means the other
client or revision took twice as long.

The emoji compares `current` with `develop` only.

| 😄 | 😐 | 😡 | 🤔 |
| --- | --- | --- | --- |
| At least 20% less time | Less than 20% change | At least 20% more time | No baseline |

A dash marks an unavailable result. If a scenario fails during warm-up on
`develop`, the runner prints the reason and skips it. Any measurement error
or failure on the current checkout stops the run.

## What is timed

The [runner](runner/) checks each response during warm-up, then uses
`timeit` to call the client method directly. Timing includes request
construction, the HTTP adapter, status checks and response processing.
The [fake sessions](clients/stubs.py) bypass request preparation in Requests
and HTTPX.

- In **20/30 query params**, ten arguments default to `None`. dataclass-rest
  and pydantic-client leave those values for Requests to drop.
- In the **2 tags** scenarios, descanso and apiroute expand the list into
  `tag=office&tag=sale`. The other clients leave that step to Requests.
- Compare **Raw Content-Type** with **Content-Type via kiss-headers** to see
  how header parsing affects descanso. Both use an empty body. pydantic-client
  exposes only the body, so it skips the header test.
- The **ORM** scenarios call a method of an in-memory source through
  a `descanso.orm` session, so HTTP is not involved. The session loads
  authors, tags and paginated comments with their authors for 1000
  articles. With a
  **cold cache** each timed call clears the identity map, then fetches and
  creates every related model; with a **warm cache** all models are found
  in the identity map. Model loaders are prepared by an untimed call.
  Revisions without `descanso.orm` skip these scenarios.
- **100 items** and **100 models** use identical requests and JSON bytes.
  The first returns dictionaries. The second builds [typed objects](clients/models.py)
  with `id: int` and `name: str` using each client's validation rules.

| Client | HTTP adapter | Model conversion |
| --- | --- | --- |
| [descanso](clients/descanso.py) | Requests | [Adaptix](../docs/configuration.rst) into dataclasses |
| [dataclass-rest](clients/dataclass_rest.py) | Requests | [Adaptix](https://pypi.org/project/dataclass-rest/0.5.0/#parsing-and-serialization) into dataclasses |
| [Uplink](clients/uplink.py) | Requests | [Pydantic converter](https://uplink.prkumar.dev/api/converters/#pydantic) |
| [apiroute](clients/apiroute.py) | HTTPX | [Pydantic TypeAdapter](https://github.com/dougyouch/apiroute#typed-returns) |
| [pydantic-client](clients/pydantic_client.py) | Requests | [Pydantic models](https://github.com/ponytailer/pydantic-client#quick-start) |

## Add a benchmark

Add a [shared scenario](scenarios/shared.py) or a [descanso-only scenario](scenarios/descanso.py).
Use `setup` for work outside the timed loop and `call` for the measured expression.
Register new clients in [create_clients()](scenarios/comparison.py) and add
their packages to `PACKAGES`. Use `exclude_clients` for unsupported calls.
