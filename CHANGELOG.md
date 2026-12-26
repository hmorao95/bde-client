# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-26

Every fault below is in all versions since 0.1.0. "Stored files to fetch
again", at the end of this section, says which files they left behind and how to
recognise them.

### Fixed

- Half-yearly series (124 of the BdE's some 11,900; the API page does not name
  this frequency) can be fetched without naming a year. The service refuses
  `MAX`, and a request without a range, for them, so `get_observations()`, the
  exports, `update_csv()`, `new_observations()` and `get_metadata()` failed, and
  took the other series of the same call with them. They are now fetched one
  year per request, as daily series are. `FREQUENCIES` names them (`S`,
  `half-yearly`), so `bde metadata` does too.
- `update_csv()` keeps one description and one unit per series. A file
  refreshed in the other language, or after the BdE had reworded a series, took
  the new texts only in the look-back window, and its dates could stand out of
  order, since the file was sorted by description before date. All stored rows
  of a refreshed series now take the new texts, with one warning in the log.
  When the values changed together with the unit (a new base year), the older
  rows keep their unit and the warning says how to replace them. Rows that only
  took new texts are no longer in what `update_csv()` returns and counts. A file
  with one description per series keeps its bytes.
- Codes with a `#`, such as `DM_Z#ES0000A95`, work on the command line. Fire
  read the `#` as the start of a comment and asked for `DM_Z`, "unknown", for 13
  codes. Names of data files with a `#` are no longer cut either. The names given
  to `--log-file` and `--cache-dir` still are, unless they stand in a second pair
  of quotes: `--log-file '"run#1.log"'`.
- Codes joined by commas (`A,B`) work whatever signs they hold, on the command
  line and inside a list in Python. A code with dots joined to a daily one ended
  in a `KeyError`.
- `--start 2026.10` is October on the command line. It was read as the number
  2026.1, which is January.
- `latest`, `observations` and `new-observations` end each printed row once.
  Redirected to a file on Windows, each row ended in two carriage returns and a
  line feed, which many programs show as an empty line after every row.
- The documentation says that a year asked for a daily series also brings the
  last business day of the year before.

### Changed

- Half-years are dated 1 January and 1 July. The service dates them 1 June and
  1 December, by their last month (the BdE's series catalogue names both
  quarters and half-years by their last month), and these dates were passed on.
  The package documents the first day of the period, months, quarters and years
  have it, and in a wide table the half-years now stand on the rows of the first
  and the third quarter. This holds for the observations, `latest_frame()`,
  `LatestValue.date` and `SeriesInfo.first_date` and `last_date`;
  `get_series_raw()` and the `raw` fields keep the service's dates.
  `update_csv()` and `new_observations()` refuse stored half-years with the old
  dates, which would otherwise stand beside the new ones as other periods.
- `start` after the end of `end` raises a `ValueError` before any request. It
  gave no rows, and `to_csv()`, `to_excel()` and `to_parquet()` then replaced an
  existing file by one that held only the header.
- `to_csv()`, `to_excel()` and `to_parquet()` log a warning when there are no
  observations, as with a `start` after the last one. The file holds only the
  column names then, as before.
- `start` and `end` refuse what has two readings (`01/09/2025`), no four-digit
  year (`26-11-01`, `Nov 26`), a comma between two numbers (`2026,10`) or is a
  decimal number (`2026.10` in Python), with the accepted forms in the message.
  These were read as 9 January 2025, 26 November 2001, November of the year 1,
  January 2026 and January 2026. Some forms that were read as meant are refused
  with them: write `9/1/2025` for 1 September as `2025-09-01`, and `31-Dec-25` or
  `31/12/25` as `2025-12-31`. Dates with one reading, such as `25/12/2026`, are
  read as before.
- `update_csv()` runs on wrapkit's shared update, `update_frame`, instead of
  chaining `read_existing`, `select_new`, `upsert` and `write_frame` itself.
  The rows it adds and keeps, the look-back window and the file's bytes (`\n`
  line endings) are the same as before. A stored file with columns other than
  the tidy ones now raises `wrapkit.incremental.SchemaChangeError` and is left
  as it is; it used to be rewritten without the extra columns.
- Require wrapkit 0.11 (`wrapkit>=0.11,<0.12`). Nothing changes for users of this package: 0.11 adds a shared update engine (`wrapkit.incremental.update_frame`) that a later release may use.
- Require wrapkit 0.10 (`wrapkit>=0.10,<0.11`). Every answer the client
  receives is now recorded with its time and hashes, and the client can record
  and replay snapshots; files written through `wrapkit.io.write_frame` are now
  the same bytes on every run and OS (CSV with `\n` line endings).

### Stored files to fetch again

- **Half-yearly series**, in files made with a year as `rango`: their rows are
  dated 1 June and 1 December. `update_csv()` stops and names the series;
  `bde metadata CODE` says `half-yearly`. Delete these rows, or the file, and
  fetch the series again by its code, or take five months off the dates:
  `df.loc[half, "date"] -= pd.DateOffset(months=5)`, where `df` was read with
  `parse_dates=["date"]` and `half` picks these rows. Excel, Parquet and wide
  files have the same dates: export them again.
- **Files refreshed with `update_csv()` in another language, or after the BdE
  reworded a series**: a series with more than one description or unit, which
  `df.groupby("series_code")[["description", "unit"]].nunique()` shows. Every
  value is right. The next `update_csv()` of the series puts the file in line. A
  daily series refreshed long ago can still show two afterwards: run
  `update_csv()` once with `lookback_days=36500`. Compute again what you derived
  from the order of the rows, such as growth rates.
- **Exports with exchanged bounds**: they hold only the header. Export them again
  with `start` before `end`.
- **Exports with a bound such as `01/11/2026`, `26-11-01` or `Nov 26`, or, on
  the command line, a month typed as `2026.10`**: they begin or end at another
  date than the one meant (11 January for `01/11/2026`, January for `2026.10`).
  Compare the first and last date of the file with the bounds you gave.
- **Output redirected to a file on Windows** (`bde observations ... > file`): an
  empty line after each row. pandas skips these lines, so what it read is right.
- **Files named with a `#` on the command line**: `rates#1.csv` was written as
  `rates`, without the ending.

## [0.2.0] - 2026-12-18

### Changed

- Require wrapkit 0.9 (`wrapkit>=0.9,<0.10`).
- Require wrapkit 0.8 (`wrapkit>=0.8,<0.9`).
- `BdEClient` is built on wrapkit's `BaseClient` (`wrapkit.client`), which
  now provides the session handling (`close`, `with`), the User-Agent, the
  timeout, the retries, the throttle and the opt-in cache. The constructor,
  methods, return values, exceptions and their messages, the limit, the cache
  default (off), the request log line and the CLI are unchanged. Small
  differences:
  - requests now carry the wrappers' User-Agent
    (`Mozilla/5.0 (compatible; bde-client/<version>; +<project URL>)`)
    instead of requests' stock one; a caller's session that sets its own
    keeps it;
  - `repr(client)` reads `BdEClient(lang='en', timeout=30.0)`;
  - the client gains a `session` property and `user_agent` and `retries`
    attributes;
  - `base_url=""` falls back to the default URL;
  - cache files are written in wrapkit's format, so answers cached by an
    earlier version are fetched again once;
  - a cache hit is logged as `Cache hit: <URL> (age …)`, after the request
    line, which is now logged on a hit too;
  - a connection error is re-raised as the same `requests` exception type,
    without the original chained to it.
- The test fixtures no longer contain real data. They keep the shape of the
  service's answers, but every value, first/last/min/max statistic and
  Source/Notes text is made up. The recorded answers included Euribor series,
  which are third-party data outside the Banco de España's terms of use.
- The README's "Data and terms" section now follows the Banco de España's
  statistics terms of use: the exact citation wording, the last-update date,
  no implied endorsement, and the exclusion of third-party data.
- Require wrapkit 0.7 (`wrapkit>=0.7,<0.8`).
- Require wrapkit 0.6 (`wrapkit>=0.6,<0.7`), whose `write_frame`
  refuses Excel output to a `.xls` name instead of writing an `.xlsx`
  workbook under it.
- The documentation is published to GitHub Pages, at
  <https://hmorao95.github.io/bde-client/>: the Docs workflow deploys the site
  on pushes to `main` instead of keeping it as a run artifact.
- Code moved to the standard wrapper layout (`cli.py`, `client.py`,
  `exceptions.py`, `models.py`): the Fire CLI (`BdECLI`, `main`, `cli`) moved
  from `__main__.py` to `cli.py`, and `__main__.py` now only runs `cli`; the
  console script now targets `bde.cli:cli`. Public imports from `bde` are
  unchanged.
- Pre-commit hooks are pinned to commit SHAs, with ruff and codespell at the
  versions in `uv.lock`. New hooks check `pyproject.toml`
  (validate-pyproject), that `uv.lock` is current (uv-lock) and the GitHub
  workflows (zizmor, actionlint, check-github-workflows). The codespell hook
  now leaves out `tests/fixtures/`, as the `pyproject.toml` skip already did.
- `.gitattributes` keeps line endings LF in the repository; `.editorconfig`
  and a pull-request template are added.
- Every import carries a comment on what the module uses it for, and every
  docstring summary starts with "This module", "This class", "This method" or
  "This function".

### Security

- The workflows' `actions/checkout` steps no longer leave the job's GitHub
  token in the checkout (`persist-credentials: false`); no job pushes.
- Dependabot proposes only releases at least seven days old (`cooldown`);
  security updates are not delayed.

## [0.1.0] - 2026-12-11

### Added

- `BdEClient`, a typed wrapper over the Banco de España statistics web service
  (`https://app.bde.es/bierest/resources/srdatosapp`), in English or Spanish
  (`lang="en"` or `"es"`), usable as a context manager.
- `get_latest()` and `latest_frame()`: the latest value of each series
  (`favoritas` request), as `LatestValue` models or a DataFrame.
- `get_metadata()`: series metadata (`listaSeries`) as `SeriesInfo` models:
  description, frequency, decimals, symbol, units, source, number of
  observations, first and last period, the Information tab as a dict and the
  links to the related PDF table and Excel file.
- `get_observations()`: series in the tidy shape shared with the author's other
  wrappers (`date`, `series_code`, `description`, `value`, `unit`), with
  `rango` (default `MAX`), `start` / `end` bounds, `wide=True` and
  `as_polars=True`. Daily series, for which the service refuses `MAX`, are
  fetched one year per request. `get_series_raw()` returns the decoded answers.
- `to_csv()`, `to_excel()` and `to_parquet()`, written through
  `wrapkit.io.write_frame`.
- `update_csv()` (incremental, with a revision look-back) and
  `new_observations()`.
- Optional on-disk cache (off by default; six hours), retries with backoff, and a
  one-request-per-second throttle (`RATE_LIMIT`; no published limit).
- `BdEError`, `BdEHTTPError` and `SeriesNotFoundError`.
- The `bde` command line (python-fire): `latest`, `metadata`, `observations`,
  `to-csv`, `to-excel`, `to-parquet`, `update-csv`, `new-observations`, with
  `--lang`, `--log-level`, `--log-file`, `--requests-per-second`,
  `--cache-dir` and `--no-cache`.
- Network-free test suite on recorded real answers, Sphinx docs, CI, docs and
  release-triggered publish workflows.

[Unreleased]: https://github.com/hmorao95/bde-client/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/hmorao95/bde-client/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/hmorao95/bde-client/compare/08290075d846...v0.2.0
[0.1.0]: https://github.com/hmorao95/bde-client/tree/08290075d846
