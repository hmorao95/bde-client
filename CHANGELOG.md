# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- `update_csv()` runs on wrapkit's shared update, `update_frame`, instead of
  chaining `read_existing`, `select_new`, `upsert` and `write_frame` itself.
  What it adds, keeps and returns is unchanged, and so are the look-back
  window and the file's bytes (sorted by series, description and date, `\n`
  line endings). A stored file with columns other than the tidy ones now
  raises `wrapkit.incremental.SchemaChangeError` and is left as it is; it used
  to be rewritten without the extra columns.
- Require wrapkit 0.11 (`wrapkit>=0.11,<0.12`). Nothing changes for users of this package: 0.11 adds a shared update engine (`wrapkit.incremental.update_frame`) that a later release may use.
- Require wrapkit 0.10 (`wrapkit>=0.10,<0.11`). Every answer the client
  receives is now recorded with its time and hashes, and the client can record
  and replay snapshots; files written through `wrapkit.io.write_frame` are now
  the same bytes on every run and OS (CSV with `\n` line endings).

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

[Unreleased]: https://github.com/hmorao95/bde-client/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/hmorao95/bde-client/compare/08290075d846...v0.2.0
[0.1.0]: https://github.com/hmorao95/bde-client/tree/08290075d846
