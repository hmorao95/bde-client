# Agent guide

Instructions for AI coding agents working in this repository. Human contributors
may find it useful too.

## What this is

`bde-client` (import name `bde`, command `bde`) is a small, typed Python wrapper
around the Banco de España (BdE) statistics web service
(`https://app.bde.es/bierest/resources/srdatosapp`, documented at
<https://www.bde.es/webbe/en/estadisticas/recursos/api-estadisticas-bde.html>).
It has two requests: `favoritas` (latest values) and `listaSeries` (series with
metadata and observations over a `rango`). The client returns typed models and
the tidy long DataFrame shared with the author's other wrappers, with date
bounds, a wide pivot, CSV/Excel/Parquet export, incremental updates, an
on-disk cache and a python-fire CLI.

Layout:

- `src/bde/`: the package.
  - `client.py`: `BdEClient`, a subclass of wrapkit's `BaseClient` (which
    brings the session, `close` and `with`, the User-Agent, the timeout, the
    retries, the throttle and the opt-in cache), the whole HTTP and data
    layer, plus the tidy, filtering and incremental helpers.
  - `models.py`: frozen dataclasses `LatestValue`, `SeriesInfo`, the
    service-date parser `api_date` and `first_day`, which dates half-years by
    their first day.
  - `exceptions.py`: `BdEError` and its subclasses.
  - `cli.py`: the Fire CLI (`BdECLI`; `main`, which returns the command's
    value for callers and tests; `cli`, the console-script entry point
    (`bde = "bde.cli:cli"`), which returns `None` so a successful command
    exits 0).
  - `__main__.py`: only imports `cli` and runs it, for `python -m bde`.
  - `__init__.py`: re-exports the public API; `py.typed` marks it typed.
- `tests/`: network-mocked pytest suite; `tests/fixtures/` holds answers in
  the service's shape with made-up values (compact JSON; see its `NOTICE.md`).
- `docs/`: the Sphinx site (built in CI, published to GitHub Pages).
- `examples/`: runnable examples (they call the live service).

Shared plumbing comes from [`wrapkit`](https://github.com/hmorao95/wrapkit),
from PyPI (`wrapkit>=0.11,<0.12` in `pyproject.toml`): the client base class
(`wrapkit.client.BaseClient`), the package logger and CLI logging, the CLI runner (`wrapkit.cli.run`, which returns the command's
value) and `set_parse_fns`, the disk cache, retries and the throttle, the tidy
shape's column order/dtypes/sort, period bounds (`period_start`/`period_end`),
polars conversion, the incremental helpers (`read_existing`, and `update_frame`
and `select_new` for `update_csv`) and every file write (`wrapkit.io.write_frame`; write files only
through it). Fix shared bugs there, release it to PyPI, then raise the bound
here. These stay here: request building, the year loop that stands in for `MAX`
(daily and half-yearly series), response parsing, the tidy `date` rule, the
inclusive full-date `end` bound and the refusal of dates with two readings.

## Setup

Managed with [uv](https://docs.astral.sh/uv/). One command:

```bash
uv sync
```

`.python-version` pins the local environment to Python 3.12, the minimum
supported version. CI sets `UV_PYTHON` for each job (3.12 for the checks,
3.12 and 3.13 for the tests). Keep that variable.

On Windows, deep checkout paths break mypy and deptry ("filename too long"):
run `git config core.longpaths true`, and if needed point uv at a short
environment path with `UV_PROJECT_ENVIRONMENT`.

Run anything through `uv run`:

```bash
uv run bde latest D_1NBAF472
uv run python -m bde --help
```

The service is public: no API key or other secret is needed, for live use or
for the tests.

## Quality gate (must pass before every commit)

CI runs exactly these; run them locally first:

```bash
uv run ruff check .
uv run ruff format --check .
uv run codespell src tests docs README.md CHANGELOG.md
uv run deptry src
uv run interrogate -c pyproject.toml src tests         # docstring coverage >= 95%
uv run mypy                                             # strict
uv run ty check
uv run pytest                                           # also checks pyproject == CITATION == README
uv run --group docs sphinx-build -W --keep-going -b html docs docs/_build/html   # docs build, warnings are errors
```

`uv run pytest` also enforces test coverage >= 95% (`fail_under` in
`[tool.coverage.report]`). The docs build runs in its own workflow
(`.github/workflows/docs.yml`). `docs/usage.md` mirrors the README from "Usage"
to "Errors": keep them in step when a feature changes.

Do not weaken the gate to make it pass. Fix the code, or if a rule is genuinely
wrong for a case, add a narrowly-scoped ignore with a comment explaining why.
Spanish words from the API that codespell mistakes for typos go in
`[tool.codespell] ignore-words-list`.

`uvx pre-commit run --all-files` runs the hooks in `.pre-commit-config.yaml`
(install them once with `uvx pre-commit install`). Besides ruff, codespell,
mypy and ty they check `pyproject.toml` (validate-pyproject), that `uv.lock`
matches it (uv-lock), and the workflows (zizmor, actionlint,
check-github-workflows). mypy and ty run through `uv run`, at the locked
versions; every other hook is pinned to a commit SHA. Update them with
`uvx pre-commit autoupdate --freeze`, then set ruff and codespell back to the
versions in `uv.lock` if it moved them past those.

## Conventions

- **Docstrings**: Google style: a summary line, an explanatory paragraph where
  useful, then `Args:` / `Returns:` / `Raises:`. `interrogate` and the ruff
  `D`/`DOC` rules enforce this. Comment non-obvious lines.
- **Typing**: `mypy --strict` and `ty check` must pass; annotate everything.
  `from __future__ import annotations` is on.
- **Exceptions**: assign the message to a `msg` variable, then `raise` (ruff
  `EM`). Package errors derive from `BdEError`; an unknown code is
  `SeriesNotFoundError`, any other refused request `BdEHTTPError`; a malformed
  success answer is a `ValueError`.
- **HTTP**: every request goes through the single `BdEClient._get` choke point,
  which calls `BaseClient._send` with `cache=True`: cache lookup, retries
  with `RETRY_POLICY` behind the shared throttle (`RATE_LIMIT`, one request
  per second, no published limit; keyed by the base URL's host and port,
  `_throttle_key`), UTF-8 (`response_encoding`), error mapping (`_check`),
  then the cache store of successes whose body is JSON (`_cacheable`);
  `_decode_json` turns a body that is not JSON into a `ValueError`.
  `_announce` logs the query URL-encoded, as it is sent. The base class adds
  the User-Agent only when the session has none or requests' stock one
  (`force_user_agent = False`), so a caller's session keeps its own. Parameters go out as a list of
  pairs, so `requests` percent-encodes `#`, `%` and `,`.
- **Cache**: off by default (`cache_dir=None`, the owner's choice). A caller
  opts in with a folder or wrapkit's `DEFAULT_CACHE_DIR` (`~/.cache/bde`);
  six-hour TTL, answers stored unaltered. Keep the default off.
- **Secrets**: none are needed today. If credentials are ever required, read
  them from environment variables; never commit, log or cache them.
- **Line length**: formatter targets 88; `E501` allows up to 150.
- **Imports**: fire is imported lazily (inside wrapkit's `run` and
  `_register_parsers` in `cli.py`) on purpose.
- **CLI options**: the series codes need Fire's default parser set to text (a `#`
  starts a comment otherwise), and that parser applies to every option without
  one of its own. Name a new option in `_register_parsers`; a test checks it.

## Service quirks (verified 2026-12-11, half-yearly series 2026-12-25)

- Answers are gzip-encoded (`requests` decodes them). Validation errors are
  HTTP 412 with JSON `{errNum, errMsgUsr, errMsgDebug}` (Spanish text, e.g.
  "La serie X no existe", "El rango MAX no es correcto"); an empty `series` or
  a wrongly cased `idioma` or `rango` (`EN`, `max`) gets an HTML page with HTTP 400.
- `favoritas` answers HTTP 200 for unknown codes, with `{codigo, errNum: 404}`
  entries next to the valid ones.
- `listaSeries` refuses `MAX` for daily series and any year before a series'
  first year or after the current one. A yearly daily answer also holds the
  last business day of the previous year.
- Half-yearly series (`codFrecuencia` `S`, 124 of some 11,900; the API page does
  not name them) accept only a year. `MAX` and `60M` are refused, and so is a
  request without `rango` ("El rango -1 no es correcto"). They are dated by the
  first day of their last month: the BdE's series catalogue names quarters and
  half-years by their last month, and there the quarter that the service dates
  1 January is `MAR`, while the half-year it dates 1 June is `JUN`. None begins
  before 1998.
- Dates are `YYYY-MM-DDT09:15:00Z` (08:15 in summer); monthly, quarterly and
  annual dates are period starts, half-yearly ones are 1 June and 1 December. `fechas` and `valores` are newest first;
  daily values are `null` on TARGET holidays.
- `simbolo` may hold HTML entities (`M&euro;`); `informacion` titles are
  language-dependent ("Units"/"Unidades"), the English observation count uses a
  dot for thousands ("10.208") and some descriptions hold HTML links.
- Codes are case-sensitive. There is no search or catalogue request.

## Tests

- Never hit the network. Register routes with `responses` through
  `tests/conftest.py`'s `add_route` (which serves a fixture gzip-encoded) and
  `lista` (the exact `listaSeries` query); unregistered URLs fail the test.
- A test that needs another answer edits a `load()`ed fixture in memory. To
  add a fixture, record a small answer for its shape, then replace every value,
  first/last/min/max statistic and Source/Notes text with made-up ones before
  committing it. Never commit real values: many series are third-party data
  (Euribor, for example) that the BdE's terms do not cover.
- CLI tests drive `bde.cli.main([...])` with an argv list.
- `tests/conftest.py` loads `wrapkit.testing` (`pytest_plugins`); its autouse
  fixtures turn on `wrapkit_sleeps` (sleeps recorded, not slept; the clock
  moves only by them), `wrapkit_fresh_throttles` (fresh throttle state) and
  `isolated_home` (a temporary home directory, so the default cache too);
  `cli_logger_fixture` undoes any CLI logging setup after each test.
- Add tests for every new behavior; keep coverage healthy.

## Dependencies

- Add runtime deps with `uv add <pkg>`; dev/typing deps go in the `dev`/`typing`
  groups in `pyproject.toml`.
- A dependency used only at runtime by pandas (e.g. `pyarrow`) must be added to
  `[tool.deptry.per_rule_ignores] DEP002`, since it is not imported directly.

## Citation and data terms

Keep `CITATION.cff` and the README citation in step with each release (the
author e-mail is the GitHub no-reply address), and keep the README "Data and
terms" section true: the MIT License covers the code only, the conditions of
the BdE's statistics terms of use (its citation wording, the last-update date,
no alteration, no implied endorsement, the third-party exclusion) are stated,
the test fixtures hold made-up values only, and no data is shipped in the
package (the sdist and wheel leave `tests/` out).

## Writing for human readers

- Code comments, docstrings, docs, changelog entries, commit messages and PR
  descriptions are read later by someone who was not in the session that
  wrote them. Write for that person.
- Describe the final code and what you verified, not what you tried. Start
  with the behaviour a user sees, or the problem being fixed, then the
  implementation. Name functions, files and parameters as they are spelled
  in the code.
- Leave out rejected approaches, intermediate edits, the tools and local
  commands you used, branch or draft status and the history of the session,
  unless the reader needs them to understand the change.
- A PR description says what changed and why. It does not list the checks CI
  runs; it does mention what a reviewer cannot see from CI, such as a run
  against a live API or a decision about a source's data terms.
- Keep existing comments that are still useful; change them only when the
  change makes them wrong.
- Before you finish, reread each text you changed as a reader who has none of
  the session's context.

## Code review

- Review thoroughly: report bugs, regressions, missing or weak tests, unclear
  code, needless complexity and anything that departs from this guide.
- Number the findings and order them from most to least severe. Give the file
  and line for each, and say whether it blocks the merge.
- Review the change itself: leave pre-existing problems in code it does not
  touch out of the review, and do not hold human authors to rules meant only
  for agents (committing as the repo owner, for example).

## Git and releases

- Work on a branch (`feature/…`, `fix/…`, `chore/…`), open a PR, and squash-merge
  once CI is green. Reference issues with `Closes #N`.
- **Commit as the repo owner.** Do not skip hooks or bypass signing.
- **Releasing** (SemVer): after merging to `main`,
  1. move the `[Unreleased]` changelog items under a new `## [X.Y.Z] - <date>`
     section and update the compare links at the bottom;
  2. bump the version in **`pyproject.toml`**, **`CITATION.cff`** (`version` and
     `date-released`), **`src/bde/__init__.py`** (`__version__`), the README
     citation line, and **`uv.lock`** (`uv lock`);
  3. commit, push, wait for CI;
  4. `git tag -a vX.Y.Z` and `gh release create vX.Y.Z`.
- Releases publish to PyPI as `bde-client`: publishing a GitHub release runs
  `.github/workflows/publish.yml` (there is no manual trigger), which checks
  that the tag, `pyproject`, `CITATION` and `__version__` agree, then runs
  `uv build` and `uv publish` through PyPI Trusted Publishing (needs the
  Trusted Publisher and the `pypi` environment). Actions are pinned to commit
  SHAs; Dependabot keeps them current.
