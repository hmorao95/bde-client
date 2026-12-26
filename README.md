# bde-client
*This project is independent and not affiliated with or endorsed by the Bank of Spain.*
*It was built to make research data extraction from the Bank of Spain less burdensome and more reproducible: every request is rate-limited, logged and recorded with its provenance.*

[![Tests](https://github.com/hmorao95/bde-client/actions/workflows/ci.yml/badge.svg)](https://github.com/hmorao95/bde-client/actions/workflows/ci.yml)
[![Docs](https://github.com/hmorao95/bde-client/actions/workflows/docs.yml/badge.svg)](https://github.com/hmorao95/bde-client/actions/workflows/docs.yml)
[![PyPI](https://img.shields.io/pypi/v/bde-client.svg)](https://pypi.org/project/bde-client/)
[![Downloads](https://static.pepy.tech/badge/bde-client/month)](https://pepy.tech/projects/bde-client)
[![GitHub release](https://img.shields.io/github/v/release/hmorao95/bde-client)](https://github.com/hmorao95/bde-client/releases)
[![Python](https://img.shields.io/badge/python-3.12%2B-blue.svg)](https://www.python.org/downloads/)
[![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)](https://github.com/astral-sh/uv)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
[![Checked with mypy](https://img.shields.io/badge/mypy-checked-2a6db2.svg)](https://mypy-lang.org/)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://github.com/pre-commit/pre-commit)
[![zizmor](https://img.shields.io/badge/%F0%9F%8C%88-zizmor-white?labelColor=white)](https://zizmor.sh/)
![Keep a Changelog](https://img.shields.io/badge/changelog-Keep%20a%20Changelog-orange.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)

A typed Python wrapper around the Banco de España (BdE)
[statistics web service](https://www.bde.es/webbe/en/estadisticas/recursos/api-estadisticas-bde.html).

The BdE publishes its statistical series (interest rates, balance of payments,
public debt and deficit, financial accounts and many more) through a small JSON
web service with two requests: the latest value of some series, and a list of
series with their metadata and observations over a range. This wrapper:

- Fetches the latest values (`get_latest`, `latest_frame`), series metadata
  (`get_metadata`: description, frequency, units, source, coverage, links to
  the related tables) and full series (`get_observations`).
- Returns the tidy long shape shared with the author's other API wrappers:
  `date` (the day for daily series, the first day of the period otherwise),
  `series_code`, `description`, `value` and `unit`, or a wide pivot.
- Gets the **full history of daily and half-yearly series** too: the service
  refuses `rango=MAX` for them, so the client fetches them one year per request.
- Exports to CSV, Excel or Parquet, and updates a CSV incrementally, picking up
  BdE revisions.
- Retries transient failures, keeps to a polite request rate and can cache
  answers on disk (off by default).
- English or Spanish descriptions (`lang="en"` or `"es"`).
- Is fully typed (strict `mypy` and `ty`, PEP 561 `py.typed`).

No API key required; the data is public.

## Installation

Python 3.12 or newer is required.

```bash
uv add bde-client
# or
pip install bde-client
```

Try it: the latest one-year Euribor, then its full history as a CSV.

```bash
bde latest D_1NBAF472
bde to-csv euribor.csv D_1NBAF472
```

## Usage

```python
from bde import BdEClient

# Use as a context manager so the HTTP session is closed for you.
with BdEClient(lang="en") as client:
    # Latest value of each series (date, value, symbol, trend).
    client.get_latest(["D_1NBAF472", "D_DNBAD172"])
    client.latest_frame("D_1NBAF472,D_DNBAD172")  # the same, as a DataFrame

    # Metadata: description, frequency, units, source, coverage, links.
    info = client.get_metadata("D_1NBAF472")[0]
    info.units, info.n_observations, info.first_date, info.links

    # Full history in the tidy shape (date, series_code, description, value, unit).
    client.get_observations("D_1NBAF472")

    # Two quarterly series, 2024 only, one column per series.
    client.get_observations(
        ["DTNPDE2010_P0000P_PS_APU", "DTNSEC2010_S0000P_APU_SUMAMOVIL"],
        rango="2024",
        wide=True,
    )

    # A daily series since 2024 (fetched one year per request).
    client.get_observations("D_DNBAD172", start="2024")

    # One-liners to files.
    client.to_csv("euribor.csv", "D_1NBAF472")
    client.to_excel("euribor.xlsx", ["D_1NBAF472", "D_DNBAD172"], start="2020")
    client.to_parquet("euribor.parquet", "D_1NBAF472")
```

What the options mean:

- `codes` accepts one code (`"D_1NBAF472"`), a comma-separated string or a
  list of either. Codes are case-sensitive. A `#` or `%` in a code is percent-encoded for
  you (`%23`, `%25`), as the service requires.
- `rango` is what the service is asked for: `"MAX"` (the default, the full
  history), a four-digit year (`"2024"` or `2024`), or a period code. The
  period codes depend on the series' frequency: daily `3M`, `12M`, `36M`;
  monthly and quarterly `30M`, `60M`, `MAX`; annual `60M`, `MAX`; half-yearly
  none, only a year. The client also takes `MAX` for daily and half-yearly
  series (see below). `None` asks for the service's default, the shortest range
  for the frequency (the latest year for half-yearly series). The service
  rejects a code that does not suit a series (an error naming it is raised).
  For a daily series, a year also brings the last business day of the year
  before, as the service sends it; `rango="2026", start="2026"` leaves it out.
- `start` and `end` then trim the result: `start="2020"`, `end="2024-Q2"`,
  `end="2024-06-15"`. A period (year, quarter, month) covers all of it, so
  `end="2024"` keeps all of 2024; a full date is inclusive. With `rango="MAX"`,
  they also limit which years of a daily or half-yearly series are fetched.
  `start` after `end` is an error, and so is a date with two readings
  (`01/09/2025`) or without a four-digit year (`26-11-01`): write
  `2025-09-01`.
- `lang` selects the language of descriptions and metadata, `"en"` (default) or
  `"es"`.

### `rango="MAX"` for daily and half-yearly series

The default asks for the full history of every series in one request. The
service refuses `MAX` for daily and half-yearly series ("El rango MAX no es
correcto"). When it does, the client looks up the frequencies with one
latest-value request, asks again with `MAX` for the other series, and fetches
each daily or half-yearly series one calendar year per request, from its first
year (or `start`) to its latest (or `end`). The 3-month Euribor (`D_DNBAD172`, since December 1998) takes about 30
requests for its whole history (one per year since 1998), so about half a minute at the default rate;
pass `start` to fetch less. No half-yearly series begins before 1998, so none
takes longer. Each yearly answer for a daily series also holds the last
business day of the year before; it is kept once.

## Tidy output

`get_observations()` returns one row per series and date:

| Column | Content |
|---|---|
| `date` | `datetime64[ns]`: the day for daily series; the first day of the month, quarter, half-year or year otherwise |
| `series_code` | The BdE series code (string) |
| `description` | The series' description (string, in the client's language) |
| `value` | `float64`; `NaN` where the service has no value (for daily series, TARGET holidays) |
| `unit` | The series' "Units" metadata (for example `Rate`, `Millions of euros`; Spanish `Porcentaje`), or its symbol (`%`, `M€`) when that is missing |

The service dates months, quarters and years by their first day, but half-years
by the first day of their last month: 1 June and 1 December. The client dates
them 1 January and 1 July, so that every period has the date of its first day
and a half-year stands on the row of the first or the third quarter in a wide
table. `get_series_raw()` and the `raw` field of the models keep the service's
dates.

Rows are sorted by `series_code`, then `date`. `wide=True` gives `date` plus
one column per series code. `as_polars=True` returns a `polars.DataFrame`
(install the `polars` extra: `pip install "bde-client[polars]"`).

## Finding series codes

The service has **no search or catalogue request**: you need to know the codes.
They appear in the BdE's [BIEST](https://app.bde.es/bie_www/) statistics tool
and in the CSV and Excel files behind the BdE's published statistical tables.
`get_metadata()` returns, in `links`, the PDF table and Excel file each series
belongs to, which list related series. This client does not read those files:
the API documentation does not describe them.

## Incremental updates

`update_csv()` keeps a tidy CSV current. The first run writes the full history;
later runs re-check, per series, the observations from `lookback_days` (730,
two years, by default) before the last stored date, append new dates and
overwrite values the BdE has revised. Older values are kept as stored; series
not yet in the file are added in full; if nothing changed, the file is not
touched. The update is wrapkit's `update_frame`: the file is sorted by series
and date and has the same bytes on every run, and a stored file with columns
other than the tidy ones raises `wrapkit.incremental.SchemaChangeError` instead
of being rewritten.

```python
client = BdEClient()
client.update_csv("rates.csv", ["D_1NBAF472", "D_DNBAD172"])  # first run
changed = client.update_csv("rates.csv")  # later: the rows added or revised
```

A series has one description and one unit in the file. If you refresh a file
in the other language, or the BdE rewords a series, all stored rows of the
refreshed series take the new texts. If the values changed together with the
unit (a new base year, for example), the rows from before the look-back window
keep the old unit, because the new one would be wrong for them;
`update_csv("rates.csv", lookback_days=36500)` replaces them once. Either case
is reported once, as a warning on the `bde` logger (see Logging).

A file with half-years dated 1 June and 1 December, written by version 0.2.0 or
earlier, is refused with a message that says how to bring it in line: the new
dates would stand beside the old ones.

`new_observations(existing)` returns only the rows newer than each series' last
date in `existing` (a tidy DataFrame or a CSV written by this library), without
looking for revisions. They carry the client's language, whatever the language
of `existing`:

```python
have = my_store.load()  # a tidy DataFrame
missing = client.new_observations(have)
```

When every series is already stored, the fetch starts at the earliest
look-back date, so a daily series is not re-read from its first year.

`to_csv()`, `to_excel()` and `to_parquet()` write the file anew each time. When
no observation lies between the bounds, as with a `start` after the last one,
the file holds only the column names and a warning is logged.

## Cache

There is no cache by default: every call asks the service, so you always get
the BdE's current data. To keep answers on disk for six hours
(`cache_ttl=6 * 3600`), pass a folder with `cache_dir="..."` (CLI
`--cache-dir`), or `cache_dir=wrapkit.cache.DEFAULT_CACHE_DIR` for
`~/.cache/bde`. Only successful answers are stored, unaltered.

## Request limits

The BdE publishes no request limit: the API page (read 11 December 2026) names
none. This client therefore sends at most **one request per second**
(`bde.client.RATE_LIMIT`). Every request waits its turn, retries included;
cache hits do not. All clients in one Python process share the budget;
separate processes are not coordinated.

Failed requests (HTTP 429 and 5xx, dropped connections) are retried up to four
times with a growing pause; a numeric `Retry-After` is waited out in full, up
to two minutes.

To go slower, pass a lower rate; asking for more than one per second raises
`wrapkit.http.RateLimitError` (a `ValueError`), and `None` or `0` means the
default:

```python
BdEClient(requests_per_second=0.5)  # one request every 2 s
```

## Command line

The CLI is generated from the library with
[python-fire](https://github.com/google/python-fire). Run `bde --help` to see
every subcommand (`python -m bde` works too; inside a uv project, prefix with
`uv run`).

```bash
# Latest values, as CSV
bde latest D_1NBAF472 D_DNBAD172

# Metadata: description (frequency; units; observations, coverage)
bde metadata D_1NBAF472

# Observations to stdout as CSV, with a range, bounds or a wide pivot
bde observations D_1NBAF472 --start 2020
bde observations DTNPDE2010_P0000P_PS_APU DTNSEC2010_S0000P_APU_SUMAMOVIL --rango 2024 --wide

# Files (path first, then the codes)
bde to-csv euribor.csv D_1NBAF472 D_DNBAD172 --start 2024
bde to-excel euribor.xlsx D_1NBAF472
bde to-parquet euribor.parquet D_1NBAF472

# Incremental updates
bde update-csv rates.csv D_1NBAF472 D_DNBAD172
bde new-observations rates.csv

# Spanish text, progress on stderr and a full debug log
bde --lang es latest D_1NBAF472 --log-level info --log-file bde.log
```

Codes, data file names, ranges and dates are taken as typed; several codes can
also be joined by commas (`A,B`). Quote a code with a `$`, which the shell would
otherwise replace, as in `'A$B'`.

An unknown code, a service error or an invalid argument prints a one-line
`Error: ...` message and exits with status 1; the traceback goes to the log.

## Logging

The library logs to the `bde` logger and stays silent until you attach a
handler: each request (its query, HTTP status and time), cache hits and each
series parsed at `DEBUG`, one summary per fetch, export or update at `INFO`,
and at `WARNING` an export without observations and what `update_csv()` did to
stored descriptions and units.

```python
import logging

logging.basicConfig(format="%(asctime)s %(name)s %(levelname)s %(message)s")
logging.getLogger("bde").setLevel(logging.INFO)
```

## Errors

Every package error derives from `bde.BdEError`. An unknown series code raises
`bde.SeriesNotFoundError` (with the codes in `.codes`); any other refused
request raises `bde.BdEHTTPError` (with `status_code`, `url` and the service's
message in `detail`).

## Documentation

A Sphinx site (installation, usage guide, API reference, glossary and
changelog) lives in `docs/`. Build it with
`uv run --group docs sphinx-build docs docs/_build/html`, then open
`docs/_build/html/index.html`. CI builds it on every push and pull request,
with warnings as errors and publishes it to
<https://hmorao95.github.io/bde-client/> from `main`.

## Development

See AGENTS.md for the conventions and the full quality gate, which CI runs on
every push and pull request:

```bash
uv sync                                                 # .venv with the dev + typing groups
uv run ruff check .                                     # lint
uv run ruff format --check .                            # formatting
uv run codespell src tests docs README.md CHANGELOG.md  # spelling
uv run deptry src                                       # dependency hygiene
uv run interrogate -c pyproject.toml src tests          # docstring coverage >= 95%
uv run mypy                                             # strict type checking
uv run ty check                                         # second type checker
uv run pytest                                           # tests + coverage >= 95%
uv run --group docs sphinx-build -W -b html docs docs/_build/html  # docs site
```

The tests never touch the network: they stub HTTP with
[`responses`](https://github.com/getsentry/responses) and serve small answers
in the service's format with made-up values (`tests/fixtures`), gzip-encoded as
the service sends them.

In a clone, `uv sync` uses Python 3.12, set in `.python-version`.

## Citation

If you use this package, please cite it (see CITATION.cff):

> Morão, H. (2026). *bde-client* (version 0.3.0). https://github.com/hmorao95/bde-client

Please also credit the underlying data source, the Banco de España.

## Data and terms

The MIT License covers this code only, not the data. The data come from the
Banco de España, whose
[Terms of Use of Banco de España Statistics](https://www.bde.es/wbe/en/estadisticas/recursos/terminos/terminos-de-uso.html)
(undated; read 17 December 2026) make its statistics free to access and reuse
on these conditions:

- cite the source as "Source: Banco de España website (www.bde.es)", or, for
  processed data, "Source: Own elaboration based on data from the Banco de
  España website (www.bde.es)";
- give the date of the last update of the data, when the original shows one;
- do not alter the information or its metadata, or distort its meaning;
- do not state or suggest that the Banco de España takes part in, sponsors or
  supports your reuse;
- if you sell or charge for a product that includes the data, say that the
  data are available free of charge on the Banco de España website;
- respect the conditions on personal data, and never try to re-identify
  anyone.

These terms do not cover third-party data. Many series on the service come
from other producers, whom the metadata's `source` field names (Euribor, for
example, is produced by the European Money Markets Institute under its own
terms). Check the producer's terms before you republish such a series.

The package ships no data. The test fixtures keep the shape of the service's
answers, but every value, statistic and source text in them is made up (see
`tests/fixtures/NOTICE.md`), and they are left out of the published package.
Not affiliated with or endorsed by the Banco de España.
