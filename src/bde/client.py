"""
This module is the HTTP client for the Banco de España (BdE) statistics web service.

The public entry point is :class:`BdEClient`. It wraps the two request types
under ``https://app.bde.es/bierest/resources/srdatosapp``: ``favoritas`` (the
latest value of each series) and ``listaSeries`` (series with metadata and
observations), and returns typed models or tidy :class:`pandas.DataFrame`
objects.
"""

from __future__ import annotations  # For postponed evaluation of annotations

import re  # For spotting the unknown-series message
from pathlib import Path  # For the output file paths
from typing import (
    TYPE_CHECKING,  # For imports needed only by the type checker
    Any,  # For loose JSON types
    Literal,  # For the ``as_polars`` overloads
    overload,  # For the pandas or polars return types
    override,  # For the hooks that override the base client
)
from urllib.parse import (
    urlencode,  # For logging the query as sent
    urlsplit,  # For the throttle key's host and port
)

import pandas as pd  # For the DataFrames the client returns
from wrapkit.client import BaseClient  # For the shared HTTP client base
from wrapkit.frames import as_polars as _to_polars  # For polars frames; name is a kwarg
from wrapkit.frames import (
    empty_tidy,  # For an empty tidy frame
    period_end,  # For the last day of a period bound
    period_start,  # For the first day of a period bound
    tidy_frame,  # For the tidy shape shared by the wrappers
)
from wrapkit.http import (
    RateLimit,  # For the request rate limit
    RetryPolicy,  # For the retry rules
)
from wrapkit.incremental import (
    read_existing,  # For reading a stored CSV
    select_new,  # For telling changed values from changed texts
    update_frame,  # For updating a stored CSV in place
)
from wrapkit.io import write_frame  # For writing CSV, Excel and Parquet files
from wrapkit.log import package_logger  # For the package logger

from bde.exceptions import (
    BdEError,  # For the base error
    BdEHTTPError,  # For non-success answers
    SeriesNotFoundError,  # For unknown series codes
)
from bde.models import (
    HALF_YEARLY,  # For the frequency the API page does not name
    LatestValue,  # For the latest-value records
    SeriesInfo,  # For the series metadata records
    api_date,  # For reading service timestamps
    first_day,  # For dating half-years by their first day
)

if TYPE_CHECKING:
    from collections.abc import (
        Callable,  # For the sort key function
        Iterable,  # For the series code arguments
    )

    import polars as pl  # For the polars return types
    import requests  # For the type of the session argument
    from wrapkit.cache import CacheDir  # For the type of the cache folder argument

DEFAULT_BASE_URL = "https://app.bde.es/bierest/resources/srdatosapp"
DEFAULT_TIMEOUT = 30.0
# Cached answers stay fresh for six hours: daily series change every business
# day, and the latest-value request is meant to be current.
DEFAULT_CACHE_TTL = 6 * 3600.0
# update_csv re-checks this many days before each series' last stored date for
# revisions: two years, enough for revised monthly and quarterly releases.
DEFAULT_LOOKBACK_DAYS = 730

#: The languages the service answers in (``idioma``).
LANGUAGES = ("en", "es")

#: The period codes ``rango`` accepts besides a four-digit year. Which ones a
#: series takes depends on its frequency: daily ``3M``, ``12M``, ``36M``;
#: monthly and quarterly ``30M``, ``60M``, ``MAX``; annual ``60M``, ``MAX``;
#: half-yearly none of them, only a year. :class:`BdEClient` also takes ``MAX``
#: for daily and half-yearly series (see :meth:`BdEClient.get_observations`).
RANGES = ("3M", "12M", "36M", "30M", "60M", "MAX")

# The BdE publishes no request limit (the API page names none, read
# 2026-12-11), so the client keeps to one request per second. Every client of
# the same host shares this budget in the process.
RATE_LIMIT = RateLimit(
    requests_per_second=1.0,
    source=(
        "no published limit; client default (none is stated at "
        "https://www.bde.es/webbe/en/estadisticas/recursos/"
        "api-estadisticas-bde.html, read 2026-12-11)"
    ),
)

# Retries for transient failures (429, 5xx, dropped connections). A numeric
# Retry-After is honoured in full up to two minutes; every attempt waits on
# the throttle.
RETRY_POLICY = RetryPolicy()

#: The dimension columns of the tidy shape, between ``date`` and ``value``.
TIDY_DIMS = ("series_code", "description")

# The package logger. As a library it only emits records; its NullHandler keeps
# them silent until an application (or the CLI, see ``bde.cli``) attaches
# a handler, e.g. ``logging.getLogger("bde").setLevel("DEBUG")``. The service
# is public and keyless, so there is nothing to redact.
_log = package_logger("bde")

# The service's message for an unknown code: "La serie NOPE_XYZ no existe".
_UNKNOWN_SERIES = re.compile(r"La serie (.+) no existe")

# Pandas period aliases of the frequencies that have one, besides daily (dates
# are period starts; ``first_day`` in ``bde.models`` sees to the half-years).
_PERIOD_ALIASES = {"M": "M", "Q": "Q", "A": "Y"}

# A date with the year last, and what follows it: 25/12/2026, 01-11-2026 10:00.
_YEAR_LAST = re.compile(r"^\s*(\d{1,2})[-/. ](\d{1,2})[-/. ](\d{4})(?!\d)(.*)$")
# A year of four digits, alone or in 202611 and 20261101 (but not 011126).
_YEAR = re.compile(r"(?<!\d)(?:\d{4}|(?:19|20)\d{4}|\d{8})(?!\d)")
_MONTHS = 12

# What identifies a stored row, and the order of the rows in a stored file.
_KEY = ["series_code", "date"]
# The texts of a row: they depend on the language, and the BdE may reword them.
_LABELS = ["description", "unit"]
# Values this close, relative to their size, count as the same observation.
_SAME_VALUE = 1e-9
# A look-back of a hundred years reaches the first date of every series.
_WHOLE_HISTORY = 36500

# The frequencies for which the service refuses ``MAX``, and a request without
# a range. Series of these are asked for by year instead.
_REFUSED: dict[str | None, tuple[str, ...]] = {
    "MAX": ("D", HALF_YEARLY),
    None: (HALF_YEARLY,),
}

# The status of the service's request-validation errors.
_VALIDATION_ERROR = 412

# A ``rango`` that names one calendar year.
_YEAR_RANGE = re.compile(r"^\d{4}$")


class BdEClient(BaseClient):
    """
    This class is a thin, typed wrapper over the BdE statistics web service.

    Example:
        >>> client = BdEClient()
        >>> df = client.get_observations("D_1NBAF472")
        >>> df.columns.tolist()
        ['date', 'series_code', 'description', 'value', 'unit']

    The client can be used as a context manager to ensure the underlying HTTP
    session is closed::

        with BdEClient(lang="es") as client:
            latest = client.get_latest(["D_1NBAF472", "D_DNBAD172"])
    """

    distribution = "bde-client"
    project_url = "https://github.com/hmorao95/bde-client"
    default_base_url = DEFAULT_BASE_URL
    default_timeout = DEFAULT_TIMEOUT
    rate_limit = RATE_LIMIT
    retry_policy = RETRY_POLICY
    logger = _log
    error_class = BdEError
    default_cache_ttl = DEFAULT_CACHE_TTL
    # The service declares UTF-8 (BaseClient's response_encoding pins it, so
    # accents never depend on guessing). A caller's session keeps its own
    # User-Agent; the client's is sent only instead of requests' stock one.
    force_user_agent = False

    def __init__(  # ruff: ignore[too-many-parameters] - keyword-only configuration
        self,
        *,
        base_url: str = DEFAULT_BASE_URL,
        lang: str = "en",
        timeout: float = DEFAULT_TIMEOUT,
        session: requests.Session | None = None,
        requests_per_second: float | None = None,
        cache_dir: CacheDir = None,
        cache_ttl: float = DEFAULT_CACHE_TTL,
    ) -> None:
        """
        This method configures the client.

        Args:
            base_url: Root URL of the web service.
            lang: Language of descriptions and metadata, ``"en"`` (default) or
                ``"es"`` (case-insensitive).
            timeout: Per-request timeout in seconds.
            session: An existing :class:`requests.Session` to reuse. When
                omitted, the client creates and owns one.
            requests_per_second: Request rate. ``None`` (default) or ``0``
                means :data:`RATE_LIMIT`, one request per second; a slower rate
                is allowed. Every client of the same host shares one budget.
            cache_dir: Directory of an on-disk answer cache. Off by default
                (``None``): every call asks the service. Pass a folder, or
                :data:`wrapkit.cache.DEFAULT_CACHE_DIR` for ``~/.cache/bde``.
            cache_ttl: Seconds a cached answer stays fresh (six hours by
                default); ``0`` always asks the service again.

        Raises:
            ValueError: If ``lang`` is not ``"en"`` or ``"es"``.
            RateLimitError: If ``requests_per_second`` is faster than
                :data:`RATE_LIMIT` (``wrapkit.http.RateLimitError``).
        """  # ruff: ignore[extraneous-docstring-exception] - RateLimitError propagates from wrapkit Throttle
        language = str(lang).strip().lower()
        if language not in LANGUAGES:
            msg = f"lang must be one of {', '.join(LANGUAGES)}, got {lang!r}."
            raise ValueError(msg)
        self.lang = language
        # BaseClient owns the session (closed by close() and ``with`` when it
        # created it), the User-Agent, the timeout, the retries, the cache and
        # the throttle: one per host, shared by every client in the process,
        # gating every network request (retries included, cache hits
        # excluded).
        super().__init__(
            # Strip a trailing slash so path joins never produce a double slash.
            base_url=base_url.rstrip("/"),
            timeout=timeout,
            session=session,
            requests_per_second=requests_per_second,
            cache_dir=cache_dir,
            cache_ttl=cache_ttl,
        )

    @override
    def _repr_fields(self) -> dict[str, object]:
        """
        This method shows the language and the timeout in ``repr``.

        Returns:
            ``lang``, then BaseClient's fields (``timeout``).
        """
        return {"lang": self.lang, **super()._repr_fields()}

    @override
    def _throttle_key(self) -> str | None:
        """
        This method shares the request budget by the base URL's host and port.

        Returns:
            The base URL's network location, or the base URL itself when it
            has none.
        """
        return urlsplit(self.base_url).netloc or self.base_url

    # -- low-level ---------------------------------------------------------

    @override
    def _announce(
        self,
        method: str,
        label: str,
        pairs: list[tuple[str, Any]],
        body: object = None,
    ) -> None:
        """
        This method logs a request at DEBUG with its query URL-encoded, as it is sent.

        Args:
            method: The HTTP method.
            label: The endpoint, ``favoritas`` or ``listaSeries``.
            pairs: The query parameters (the service is keyless).
            body: Always ``None``: every request is a GET.
        """
        del body
        self.logger.debug("%s %s %s", method, label, urlencode(pairs))

    @override
    def _check(self, resp: requests.Response, label: str) -> None:
        """
        This method turns a non-success answer into the package's exception.

        Args:
            resp: The answer.
            label: The endpoint.

        Raises:
            SeriesNotFoundError: If the service reports an unknown series code.
            BdEHTTPError: If the response status is not a success code.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by _raise_for_error
        del label
        if not resp.ok:
            _raise_for_error(resp)

    @override
    def _cacheable(self, resp: requests.Response) -> bool:
        """
        This method keeps a success that is not JSON out of the cache.

        Args:
            resp: A success answer.

        Returns:
            Whether the body is JSON (only those are stored).
        """
        try:
            resp.json()
        except ValueError:
            return False
        return True

    @override
    def _decode_json(self, resp: requests.Response, label: str) -> Any:
        """
        This method decodes a JSON answer.

        Args:
            resp: A success answer.
            label: The endpoint.

        Returns:
            The decoded payload.

        Raises:
            ValueError: If the answer is not JSON.
        """
        del label
        try:
            return resp.json()
        except ValueError as exc:
            msg = f"BdE answered {resp.url} with a body that is not JSON."
            raise ValueError(msg) from exc

    def _get(self, endpoint: str, params: list[tuple[str, str]]) -> Any:
        """
        This method performs a GET request (or reads the cache) and returns the JSON body.

        ``requests`` percent-encodes the parameters, so a ``#`` in a series
        code goes out as ``%23`` and a ``%`` as ``%25``, as the service
        requires. Answers are gzip-encoded; ``requests`` decodes them. Only
        successful JSON answers are stored in the cache.

        Args:
            endpoint: ``"favoritas"`` or ``"listaSeries"``.
            params: The query parameters, in order.

        Returns:
            The decoded JSON payload.

        Raises:
            SeriesNotFoundError: If the service reports an unknown series code.
            BdEHTTPError: If the response status is not a success code.
            ValueError: If a success response is not JSON.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by _check and _decode_json
        response = self._send(
            "GET", endpoint, params=params, label=endpoint, cache=True
        )
        return self._decode_json(response, endpoint)

    def _lista(self, codes: list[str], rango: str | None) -> list[dict[str, Any]]:
        """
        This method runs one ``listaSeries`` request.

        Args:
            codes: Series codes.
            rango: Period code or year, or ``None`` for the service's default
                (the shortest range for the frequency).

        Returns:
            One object per series, in the service's order.
        """
        params = [("idioma", self.lang), ("series", ",".join(codes))]
        if rango is not None:
            params.append(("rango", rango))
        return _as_list(self._get("listaSeries", params))

    # -- latest values -----------------------------------------------------

    def get_latest(self, codes: str | Iterable[str]) -> list[LatestValue]:
        """
        This method fetches the latest published value of one or more series.

        Args:
            codes: A series code, a comma-separated string of codes, or an
                iterable of codes.

        Returns:
            One :class:`LatestValue` per code, in the requested order.

        Raises:
            SeriesNotFoundError: If any code is unknown to the service.
        """
        wanted = _normalise_codes(codes)
        params = [("idioma", self.lang), ("series", ",".join(wanted))]
        payload = _as_list(self._get("favoritas", params))
        # An unknown code comes back as {"codigo": ..., "errNum": 404}, next to
        # the valid answers, with HTTP 200.
        missing = [str(item.get("codigo")) for item in payload if "errNum" in item]
        if missing:
            raise SeriesNotFoundError(missing)
        values = [LatestValue.from_dict(item) for item in payload]
        _log.info("Fetched the latest value of %d series", len(values))
        return _in_order(values, wanted, lambda v: v.code)

    def latest_frame(self, codes: str | Iterable[str]) -> pd.DataFrame:
        """
        This method fetches the latest values as a DataFrame, one row per series.

        Args:
            codes: Series codes (see :meth:`get_latest`).

        Returns:
            Columns ``series_code``, ``description`` (the short description),
            ``frequency``, ``date`` (as :meth:`get_observations` dates it),
            ``value``, ``symbol`` and ``trend``.
        """
        rows = [
            {
                "series_code": v.code,
                "description": v.short_description,
                "frequency": v.frequency,
                "date": pd.Timestamp(v.date),
                "value": v.value,
                "symbol": v.symbol,
                "trend": v.trend,
            }
            for v in self.get_latest(codes)
        ]
        frame = pd.DataFrame(rows)
        frame["value"] = frame["value"].astype("float64")
        return frame

    # -- metadata ----------------------------------------------------------

    def get_metadata(self, codes: str | Iterable[str]) -> list[SeriesInfo]:
        """
        This method fetches the metadata of one or more series.

        One ``listaSeries`` request with the service's default (shortest)
        range, so it stays small; the observations it carries are ignored.
        The service has no default range for half-yearly series: with one of
        them in ``codes``, the client also asks for the latest values and for
        the latest year of each half-yearly series.

        Args:
            codes: Series codes (see :meth:`get_latest`).

        Returns:
            One :class:`SeriesInfo` per code, in the requested order.

        Raises:
            SeriesNotFoundError: If any code is unknown to the service.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by _get
        wanted = _normalise_codes(codes)
        return [SeriesInfo.from_dict(item) for item in self._fetch(wanted, None)]

    def get_series_raw(
        self, codes: str | Iterable[str], rango: str | int | None = "MAX"
    ) -> list[dict[str, Any]]:
        """
        This method fetches the decoded ``listaSeries`` objects of one or more series.

        For ``rango="MAX"`` the daily and half-yearly series are assembled
        year by year (the service refuses ``MAX`` for them); their ``fechas``
        and ``valores`` then hold the whole history, newest first, with the
        one-day overlap between years of a daily series left in. The dates are
        the service's: half-years are dated 1 June and 1 December here.

        Args:
            codes: Series codes (see :meth:`get_latest`).
            rango: ``MAX`` (default), a period code from :data:`RANGES`, a
                four-digit year, or ``None`` for the service's default range
                (the latest year for half-yearly series, which have none).

        Returns:
            The raw objects, in the requested order.
        """
        return self._fetch(_normalise_codes(codes), _normalise_rango(rango))

    def _fetch(
        self,
        codes: list[str],
        rango: str | None,
        start_year: int | None = None,
        end_year: int | None = None,
    ) -> list[dict[str, Any]]:
        """
        This method fetches ``listaSeries`` objects, by year where the service refuses the range.

        The range is tried for every code at once; only if the service
        refuses it (``MAX`` with a daily or half-yearly series among them, no
        range with a half-yearly one) are the frequencies looked up.

        Args:
            codes: Normalised series codes.
            rango: Normalised range.
            start_year: First year a ``MAX`` fetch by year needs, if bounded.
            end_year: Last year a ``MAX`` fetch by year needs, if bounded.

        Returns:
            One object per series, in the order of ``codes``.

        Raises:
            BdEHTTPError: If the service refuses the request for another
                reason than the ones above.
        """
        if rango not in _REFUSED:
            return _in_order(self._lista(codes, rango), codes, _code_of)
        try:
            return _in_order(self._lista(codes, rango), codes, _code_of)
        except BdEHTTPError as exc:
            # "El rango MAX no es correcto", or "El rango -1 no es correcto"
            # without a range; anything else is a real error.
            if (
                exc.status_code != _VALIDATION_ERROR
                or "rango" not in exc.detail.lower()
            ):
                raise
        # The latest-value request (one call for every code) tells which
        # series the service refuses the range for.
        latest = {v.code: v for v in self.get_latest(codes)}
        by_year = [c for c in codes if latest[c].frequency in _REFUSED[rango]]
        others = [c for c in codes if c not in by_year]
        payloads: list[dict[str, Any]] = self._lista(others, rango) if others else []
        for code in by_year:
            last_year = latest[code].date.year
            if rango is None:
                payloads.extend(self._lista([code], str(last_year)))
            else:
                payloads.append(
                    self._history_by_year(code, last_year, start_year, end_year)
                )
        return _in_order(payloads, codes, _code_of)

    def _history_by_year(
        self,
        code: str,
        last_year: int,
        start_year: int | None,
        end_year: int | None,
    ) -> dict[str, Any]:
        """
        This method assembles a daily or half-yearly series' history from one request per year.

        The latest year is fetched first: its answer names the first period
        (``fechaInicio``), which bounds the loop. Each yearly answer of a
        daily series also holds the last business day of the year before; the
        frame builder drops those duplicates.

        Args:
            code: The series code.
            last_year: Year of the series' latest value.
            start_year: First year needed, or ``None`` for the series' start.
            end_year: Last year needed, or ``None`` for the latest year.

        Returns:
            The latest year's object with ``fechas`` and ``valores`` extended
            by the earlier years, newest first.
        """
        newest = self._lista([code], str(last_year))[0]
        first_year = api_date(newest["fechaInicio"]).year
        low = max(first_year, start_year or first_year)
        high = min(last_year - 1, end_year or last_year)
        dates = list(newest.get("fechas") or [])
        values = list(newest.get("valores") or [])
        for year in range(high, low - 1, -1):
            part = self._lista([code], str(year))[0]
            dates.extend(part.get("fechas") or [])
            values.extend(part.get("valores") or [])
        _log.debug("Series %s: %d rows from %d to %d", code, len(dates), low, last_year)
        return {**newest, "fechas": dates, "valores": values}

    # -- observations ------------------------------------------------------

    @overload
    def get_observations(
        self,
        codes: str | Iterable[str],
        *,
        rango: str | int | None = ...,
        start: str | None = ...,
        end: str | None = ...,
        wide: bool = ...,
        as_polars: Literal[False] = ...,
    ) -> pd.DataFrame: ...

    @overload
    def get_observations(
        self,
        codes: str | Iterable[str],
        *,
        rango: str | int | None = ...,
        start: str | None = ...,
        end: str | None = ...,
        wide: bool = ...,
        as_polars: Literal[True],
    ) -> pl.DataFrame: ...

    def get_observations(
        self,
        codes: str | Iterable[str],
        *,
        rango: str | int | None = "MAX",
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
        as_polars: bool = False,
    ) -> pd.DataFrame | pl.DataFrame:
        """
        This method fetches observations of one or more series as a tidy DataFrame.

        The default ``rango="MAX"`` asks for the full history: one request
        for all the series. The service refuses ``MAX`` when any of them is
        daily or half-yearly; the client then asks for the latest values (one
        request) to learn the frequencies, fetches the other series with
        ``MAX`` in one request, and each daily or half-yearly series one year
        per request (only the years between ``start`` and ``end`` when given).

        Args:
            codes: A series code, a comma-separated string of codes, or an
                iterable of codes.
            rango: ``"MAX"`` (default), a period code (``"3M"``, ``"12M"``,
                ``"36M"`` for daily series; ``"30M"``, ``"60M"`` for monthly
                and quarterly ones, ``"60M"`` for annual ones), a four-digit
                year, or ``None`` for the service's default (the shortest
                range for the frequency; the latest year for half-yearly
                series, which have none). The service rejects a code that
                does not suit a series' frequency. For a daily series, a year
                also brings the last business day of the year before, as the
                service sends it; give the year as ``start`` too to leave it
                out.
            start: Keep observations on or after this date or period
                (``"2020"``, ``"2020-Q2"``, ``"2020-06"``, ``"2020-06-15"``).
                A date with two readings, such as ``"01/09/2020"``, is
                refused.
            end: Keep observations up to this date or period; a period covers
                all of it (``"2024"`` keeps all of 2024).
            wide: When ``True``, pivot to ``date`` plus one column per series
                code.
            as_polars: When ``True``, return a :class:`polars.DataFrame`
                (requires the ``polars`` extra).

        Returns:
            The tidy long shape: ``date`` (``datetime64[ns]``, the day for
            daily series and the first day of the period otherwise; the
            service dates half-years 1 June and 1 December, here they are
            1 January and 1 July, on the rows of the first and third quarter),
            ``series_code``, ``description``, ``value`` (``float64``, NaN where
            the service has no value) and ``unit`` (the series' "Units"
            metadata, or its symbol when that is missing), sorted by series
            code then date. With ``wide=True``, one column per series code.

        Raises:
            SeriesNotFoundError: If any code is unknown to the service.
            ValueError: If ``rango`` is not a known period code or year, a
                bound cannot be parsed or has two readings, or ``start`` is
                after ``end``.
        """  # ruff: ignore[extraneous-docstring-exception] - raised by _get and the helpers
        wanted = _normalise_codes(codes)
        bounds = _bounds(start, end)
        payloads = self._fetch(
            wanted,
            _normalise_rango(rango),
            start_year=bounds[0].year if bounds[0] is not None else None,
            end_year=_last_instant(bounds[1]).year if bounds[1] is not None else None,
        )
        frame = _filter_dates(_to_tidy(payloads), bounds)
        _log.info("Fetched %d observations for %d series", len(frame), len(wanted))
        if wide:
            frame = _to_wide(frame)
        return _to_polars(frame, "bde-client") if as_polars else frame

    def to_csv(
        self,
        path: str | Path,
        codes: str | Iterable[str],
        *,
        rango: str | int | None = "MAX",
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> int:
        """
        This method fetches observations and writes them to a CSV file.

        When there are none, the file holds only the column names and a
        warning is logged.

        Args:
            path: Destination CSV path.
            codes: Series codes (see :meth:`get_observations`).
            rango: Range requested from the service (see
                :meth:`get_observations`).
            start: Lower date bound (see :meth:`get_observations`).
            end: Upper date bound (see :meth:`get_observations`).
            wide: Write one column per series code.

        Returns:
            The number of rows written.
        """
        frame = self.get_observations(
            codes, rango=rango, start=start, end=end, wide=wide
        )
        _write(frame, path, "csv")
        _log.info("Wrote %d rows to %s", len(frame), path)
        return len(frame)

    def to_excel(
        self,
        path: str | Path,
        codes: str | Iterable[str],
        *,
        rango: str | int | None = "MAX",
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> int:
        """
        This method fetches observations and writes them to an Excel workbook (sheet ``data``).

        When there are none, the file holds only the column names and a
        warning is logged.

        Args:
            path: Destination ``.xlsx`` path.
            codes: Series codes (see :meth:`get_observations`).
            rango: Range requested from the service (see
                :meth:`get_observations`).
            start: Lower date bound (see :meth:`get_observations`).
            end: Upper date bound (see :meth:`get_observations`).
            wide: Write one column per series code.

        Returns:
            The number of rows written.
        """
        frame = self.get_observations(
            codes, rango=rango, start=start, end=end, wide=wide
        )
        _write(frame, path, "excel")
        _log.info("Wrote %d rows to %s", len(frame), path)
        return len(frame)

    def to_parquet(
        self,
        path: str | Path,
        codes: str | Iterable[str],
        *,
        rango: str | int | None = "MAX",
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> Path:
        """
        This method fetches observations and writes them to a Parquet file.

        When there are none, the file holds only the column names and a
        warning is logged.

        Args:
            path: Destination ``.parquet`` path.
            codes: Series codes (see :meth:`get_observations`).
            rango: Range requested from the service (see
                :meth:`get_observations`).
            start: Lower date bound (see :meth:`get_observations`).
            end: Upper date bound (see :meth:`get_observations`).
            wide: Write one column per series code.

        Returns:
            The path that was written.
        """
        frame = self.get_observations(
            codes, rango=rango, start=start, end=end, wide=wide
        )
        written = _write(frame, path, "parquet")
        _log.info("Wrote %d rows to %s", len(frame), written)
        return written

    # -- incremental -------------------------------------------------------

    def new_observations(
        self,
        existing: pd.DataFrame | str | Path | None,
        codes: str | Iterable[str] | None = None,
    ) -> pd.DataFrame:
        """
        This method returns only the observations newer than what ``existing`` holds.

        For each series the latest stored ``date`` is the cutoff and only
        strictly later rows are returned; series absent from ``existing`` come
        in full. Unlike :meth:`update_csv`, revised older values are not
        looked for. The rows carry the description and unit in the client's
        language, whatever the language of ``existing``.

        Args:
            existing: A tidy DataFrame, a CSV written by this library, or
                ``None`` for a first run.
            codes: Series to refresh; inferred from ``existing`` when ``None``.

        Returns:
            Only the new rows, in the tidy shape.

        Raises:
            ValueError: If ``existing`` dates half-years 1 June and 1 December
                (see :meth:`update_csv`).
        """  # ruff: ignore[extraneous-docstring-exception] - raised by the helpers
        existing_df = _load_existing(existing)
        _, fresh = self._fetch_after(existing_df, codes, lookback_days=None)
        return fresh

    def update_csv(
        self,
        path: str | Path,
        codes: str | Iterable[str] | None = None,
        *,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    ) -> pd.DataFrame:
        """
        This method incrementally updates a tidy CSV file in place.

        On the first run (file missing) the full history is written. Later
        runs compare, for each series, the fetched observations from
        ``lookback_days`` before its last stored date onwards with what the
        file holds, since the BdE revises recent figures. Rows are upserted on
        series code and date: new dates are appended, and revised values
        overwrite the stored ones; older values are kept as stored. Series not
        yet in the file are added in full. The file is left untouched when
        nothing is new or revised. The update is wrapkit's ``update_frame``:
        the file is sorted by series and date, and has the same bytes on every
        run. A stored file with columns other than the tidy ones raises
        ``wrapkit.incremental.SchemaChangeError``.

        A series keeps one description and one unit. When they differ from the
        stored ones because the file was made in the other language, or the
        BdE reworded them, every stored row of the updated series takes the
        new ones and a warning in the log names the series. When the values
        changed with them (a new base year, say), the older rows keep theirs,
        since the new unit would be wrong for them; the warning then says how
        to fetch these rows again.

        Args:
            path: The CSV file to create or update.
            codes: Series to refresh; required on the first run, otherwise
                inferred from the file.
            lookback_days: Days before each series' last stored date that are
                re-checked for revisions (two years by default; ``0``
                re-checks only the last stored date).

        Returns:
            The rows newly added or whose value was revised (empty when the
            file was current). Rows that only took another description or unit
            are not among them.

        Raises:
            ValueError: If ``lookback_days`` is negative, or the file dates
                the half-years of a series 1 June and 1 December, as files
                written by version 0.2.0 or earlier with a year as ``rango``
                do. Delete those rows, or take five months off their dates.
        """
        if lookback_days < 0:
            msg = f"lookback_days must be zero or more, got {lookback_days!r}"
            raise ValueError(msg)
        csv_path = Path(path)
        existing_df = _load_existing(csv_path)
        fetched, fresh = self._fetch_after(
            existing_df, codes, lookback_days=lookback_days
        )
        relabelled = _relabelled(existing_df, fetched, csv_path)
        if not relabelled.empty:
            # update_frame keeps the last row of a date that is in both.
            fresh = pd.concat([relabelled, fresh], ignore_index=True)
        result = update_frame(
            csv_path,
            fresh,
            _KEY,
            _KEY,
            value_cols=["value", *_LABELS],
            number_cols=["value"],
        )
        changes = select_new(result.changes, existing_df, _KEY, ["value"])
        if result.created:
            _log.info("Created %s with %d rows", csv_path, result.rows)
        elif not result.written:
            _log.info("%s is already up to date", csv_path)
        else:
            _log.info(
                "Added or revised %d observations in %s (%d rows total)",
                len(changes),
                csv_path,
                result.rows,
            )
        return changes

    def _fetch_after(
        self,
        existing_df: pd.DataFrame,
        codes: str | Iterable[str] | None,
        *,
        lookback_days: int | None,
    ) -> tuple[pd.DataFrame, pd.DataFrame]:
        """
        This method fetches the target series, keeping rows past each stored series' cutoff.

        The cutoff is the latest date ``existing_df`` holds for the series.
        With ``lookback_days=None`` only rows strictly after it are kept;
        otherwise rows on or after ``lookback_days`` before it are kept, so
        revised values can be compared. Series absent from ``existing_df`` are
        kept in full. When every series is stored, the fetch starts at the
        earliest cutoff, so a daily series is not re-read from its first year.

        Args:
            existing_df: The stored rows, as :func:`_load_existing` returns.
            codes: Series to refresh; inferred from ``existing_df`` when
                ``None``.
            lookback_days: Days re-checked before the cutoff, or ``None`` for a
                strictly-newer cutoff.

        Returns:
            All the fetched rows, and those past each series' cutoff, in the
            tidy shape.

        Raises:
            ValueError: If no series can be determined (empty ``existing_df``
                and no ``codes``).
        """
        if codes is not None:
            wanted = _normalise_codes(codes)
        elif not existing_df.empty:
            wanted = [str(c) for c in existing_df["series_code"].unique()]
        else:
            msg = "Provide series codes when there is no existing data to update."
            raise ValueError(msg)

        last_seen: dict[str, pd.Timestamp] = {}
        if not existing_df.empty:
            maxima = (
                existing_df.dropna(subset=["date"]).groupby("series_code")["date"].max()
            )
            last_seen = {str(code): pd.Timestamp(ts) for code, ts in maxima.items()}
        window = pd.Timedelta(days=lookback_days or 0)

        start_year: int | None = None
        if wanted and all(c in last_seen for c in wanted):
            start_year = (min(last_seen[c] for c in wanted) - window).year
        payloads = self._fetch(wanted, "MAX", start_year=start_year)
        _refuse_old_half_years(existing_df, payloads)
        fetched = fresh = _to_tidy(payloads)
        _log.info("Fetched %d observations for %d series", len(fetched), len(wanted))

        if not fresh.empty and last_seen:
            cutoff = pd.to_datetime(fresh["series_code"].astype(str).map(last_seen))
            after = (
                fresh["date"] > cutoff
                if lookback_days is None
                else fresh["date"] >= cutoff - window
            )
            fresh = fresh[(cutoff.isna() | after).to_numpy()].reset_index(drop=True)
        _log.debug(
            "%d observations across %d series past the existing data's cutoff",
            len(fresh),
            len(wanted),
        )
        return fetched, fresh


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _raise_for_error(response: requests.Response) -> None:
    """
    This function turns a non-success answer into the package's exception.

    The service answers a validation error with HTTP 412 and a JSON body
    (``errNum``, ``errMsgUsr``, ``errMsgDebug``); an unknown series code is one
    of them. A malformed request gets an HTML error page with HTTP 400.

    Args:
        response: The failed response.

    Raises:
        SeriesNotFoundError: If the body names an unknown series code.
        BdEHTTPError: Otherwise.
    """
    detail = ""
    try:
        body = response.json()
    except ValueError:
        # An HTML error page: keep a short slice, the rest is noise.
        body = None
        detail = " ".join(response.text.split())[:200]
    if isinstance(body, dict):
        detail = str(body.get("errMsgDebug") or body.get("errMsgUsr") or "")
        if match := _UNKNOWN_SERIES.search(detail):
            raise SeriesNotFoundError([match.group(1)])
    raise BdEHTTPError(response.status_code, response.url, detail)


def _as_list(payload: Any) -> list[dict[str, Any]]:
    """
    This function checks that a success payload is a list of objects.

    Args:
        payload: The decoded JSON.

    Returns:
        The payload, typed as a list of objects.

    Raises:
        ValueError: If it is not a list of objects.
    """
    if isinstance(payload, list) and all(isinstance(i, dict) for i in payload):
        return payload
    msg = f"Unexpected BdE response: expected a list of objects, got {type(payload).__name__}."
    raise ValueError(msg)


def _code_of(item: dict[str, Any]) -> str:
    """
    This function returns the series code of a ``listaSeries`` object.

    Args:
        item: One object of the answer.

    Returns:
        Its ``serie`` field.
    """
    return str(item.get("serie", ""))


def _in_order[T](items: list[T], codes: list[str], key: Callable[[T], str]) -> list[T]:
    """
    This function sorts ``items`` into the order of ``codes``, keeping unmatched ones last.

    Args:
        items: Objects from the service.
        codes: The requested order.
        key: Returns an object's series code.

    Returns:
        The objects, requested codes first (the service may answer in another
        order or spell a code differently; such objects keep their place
        after the matched ones).
    """
    rank = {code: i for i, code in enumerate(codes)}
    return sorted(items, key=lambda item: rank.get(key(item), len(codes)))


def _write(
    frame: pd.DataFrame, path: str | Path, kind: Literal["csv", "excel", "parquet"]
) -> Path:
    """
    This function writes a table, with a warning in the log when it has no rows.

    ``start`` can lie after the last observation, which only the answer tells.
    The file is written anew then too, so that it never keeps older rows that
    do not belong to the bounds.

    Args:
        frame: The rows to write.
        path: The destination.
        kind: The format, as ``write_frame`` names it.

    Returns:
        The path written.
    """
    if frame.empty:
        _log.warning("No observations found: %s holds only the column names", path)
    return write_frame(frame, path, kind)


def _normalise_codes(codes: str | Iterable[str]) -> list[str]:
    """
    This function turns the ``codes`` argument into a list of distinct codes.

    Args:
        codes: One code, a comma-separated string, or an iterable of either
            (no code of the BdE holds a comma).

    Returns:
        The codes, stripped, without duplicates, in their first order.

    Raises:
        ValueError: If no code is given.
    """
    given = [codes] if isinstance(codes, str) else [str(c) for c in codes]
    raw = [c.strip() for text in given for c in text.split(",")]
    wanted = list(dict.fromkeys(c for c in raw if c))
    if not wanted:
        msg = "Give at least one BdE series code."
        raise ValueError(msg)
    return wanted


def _normalise_rango(rango: str | int | None) -> str | None:
    """
    This function validates the ``rango`` argument.

    The service is case-sensitive (``max`` gets an HTML error page), so the
    code is upper-cased.

    Args:
        rango: A period code, a year, or ``None``.

    Returns:
        The canonical text, or ``None``.

    Raises:
        ValueError: If ``rango`` is neither a known period code nor a year.
    """
    if rango is None:
        return None
    text = str(rango).strip().upper()
    if text in RANGES or _YEAR_RANGE.match(text):
        return text
    msg = (
        f"rango must be a four-digit year or one of {', '.join(RANGES)}, got {rango!r}."
    )
    raise ValueError(msg)


def _date_label(value: object) -> str:
    """
    This function checks that a bound has one reading, and returns it as text.

    A slip here would go unseen: pandas reads ``01/11/2026`` as 11 January,
    ``Nov 26`` as November of the year 1, and ``2026,10`` as January.

    Args:
        value: The bound: text, or a date or timestamp object.

    Returns:
        The text; a date with the day or the month first as ``YYYY-MM-DD``.

    Raises:
        ValueError: If the bound has two readings, has no four-digit year, is
            a decimal number or holds a comma between two numbers.
    """
    forms = "Write a date as 2026-11-01, a period as 2026-11, 2026-Q4 or 2026."
    label = str(value)
    if isinstance(value, float):
        # 2026.10 is the number 2026.1: October cannot be told from January.
        msg = f"A bound cannot be a decimal number, got {label}. {forms}"
        raise ValueError(msg)  # ruff: ignore[type-check-without-type-error] - like every other bad bound
    if re.search(r"\d,\d", label):
        msg = f"A comma stands between two numbers in {label!r}. {forms}"
        raise ValueError(msg)
    if any(c.isdigit() for c in label) and not _YEAR.search(label):
        msg = f"No four-digit year in {label!r}. {forms}"
        raise ValueError(msg)
    if (match := _YEAR_LAST.match(label)) is None:
        return label
    first, second, year, rest = match.groups()
    day, month = sorted((int(first), int(second)), reverse=True)
    if day != month and day <= _MONTHS:
        msg = f"{label!r} has two readings: day or month first. {forms}"
        raise ValueError(msg)
    return f"{year}-{month:02}-{day:02}{rest}"


def _bounds(
    start: str | None, end: str | None
) -> tuple[pd.Timestamp | None, tuple[pd.Timestamp, bool] | None]:
    """
    This function parses the ``start`` and ``end`` bounds.

    Args:
        start: Lower bound text, or ``None``.
        end: Upper bound text, or ``None``.

    Returns:
        The first instant of ``start``, and the upper bound with whether it is
        inclusive: a period (year, quarter, month) ends at the exclusive start
        of the next one; a full date is inclusive.

    Raises:
        ValueError: If ``start`` is after the end of ``end``. No observation
            can lie between them, and an export would hold none.
    """
    low = period_start(_date_label(start)) if start is not None else None
    high: tuple[pd.Timestamp, bool] | None = None
    if end is not None:
        label = _date_label(end)
        bound = period_end(label)
        high = (bound, bound == period_start(label))
        if low is not None and low > _last_instant(high):
            msg = f"start ({start}) is after end ({end})."
            raise ValueError(msg)
    return low, high


def _last_instant(high: tuple[pd.Timestamp, bool]) -> pd.Timestamp:
    """
    This function returns the last instant an upper bound admits.

    Args:
        high: The bound and whether it is inclusive.

    Returns:
        The bound itself when inclusive, else one nanosecond before it.
    """
    bound, inclusive = high
    return bound if inclusive else bound - pd.Timedelta(1, "ns")


def _filter_dates(
    frame: pd.DataFrame,
    bounds: tuple[pd.Timestamp | None, tuple[pd.Timestamp, bool] | None],
) -> pd.DataFrame:
    """
    This function keeps the rows of a tidy frame between the bounds.

    Args:
        frame: A tidy frame.
        bounds: As :func:`_bounds` returns.

    Returns:
        The rows within the bounds (the frame itself when there are none).
    """
    low, high = bounds
    if frame.empty or (low is None and high is None):
        return frame
    mask = pd.Series(data=True, index=frame.index)
    if low is not None:
        mask &= frame["date"] >= low
    if high is not None:
        bound, inclusive = high
        mask &= frame["date"] <= bound if inclusive else frame["date"] < bound
    return frame[mask].reset_index(drop=True)


def _relabelled(
    stored: pd.DataFrame, fetched: pd.DataFrame, path: Path
) -> pd.DataFrame:
    """
    This function returns the stored rows that take their series' present description and unit.

    The texts change with the language and when the BdE rewords them; the
    values then stay. A new unit that comes with other values (a new base
    year) must not be written on the old values. The two are told apart by the
    dates that are both stored and fetched.

    Args:
        stored: The stored rows, in the tidy shape.
        fetched: All the fetched rows, in the tidy shape.
        path: The stored file, for the log.

    Returns:
        Those rows with the present texts (often none).
    """
    texts = fetched.drop_duplicates("series_code").set_index("series_code")[_LABELS]
    rows = stored[stored["series_code"].isin(texts.index)].sort_values("date")
    # A blank text comes back from a CSV as a missing one.
    old = rows[_LABELS].fillna("")
    new = texts.loc[rows["series_code"]].fillna("").set_axis(rows.index)
    differ = (old != new).any(axis=1)
    if not differ.any():
        return rows[differ]

    # One group per series and stored text, compared on the common dates.
    groups = [rows["series_code"], old["description"], old["unit"]]
    now = rows[_KEY].merge(fetched, on=_KEY, how="left")["value"].set_axis(rows.index)
    # A zero is the same in every unit, so it says nothing about the others.
    known = differ & rows["value"].notna() & now.notna() & (now != 0)
    close = (rows["value"] - now).abs() <= _SAME_VALUE * now.abs()
    # The BdE may have revised some values since; half of them settle it.
    share = close.where(known).astype("float64").groupby(groups).transform("mean")
    same = differ & (share >= 0.5)  # ruff: ignore[magic-value-comparison] - explained above
    if same.any():
        _log.warning(
            "The stored rows of %s in %s take the description and unit the "
            "service gives now",
            ", ".join(rows.loc[same, "series_code"].unique()),
            path,
        )
    # Once the latest stored row has the present texts, this was said before.
    latest = ~rows["series_code"].duplicated(keep="last")
    kept = rows.loc[differ & ~same & latest, "series_code"].unique()
    if len(kept):
        _log.warning(
            "The description or unit of %s changed, and the values do not show "
            "that the unit is still the same: the rows in %s from before the "
            "look-back window keep the old ones. Run update_csv once with "
            "lookback_days=%d to replace them",
            ", ".join(kept),
            path,
            _WHOLE_HISTORY,
        )
    taken = rows[same].copy()
    taken[_LABELS] = new[same]
    return taken


def _refuse_old_half_years(
    stored: pd.DataFrame, payloads: list[dict[str, Any]]
) -> None:
    """
    This function refuses stored half-years dated by their last month.

    Up to version 0.2.0 the client passed on the service's dates, 1 June and
    1 December. New rows, dated 1 January and 1 July, would stand beside them
    as if they were other periods.

    Args:
        stored: The stored rows, in the tidy shape.
        payloads: The fetched ``listaSeries`` objects, which name the
            frequencies.

    Raises:
        ValueError: If a half-yearly series has stored rows of June or December.
    """
    half = [_code_of(p) for p in payloads if p.get("codFrecuencia") == HALF_YEARLY]
    rows = stored[stored["series_code"].isin(half)]
    old = rows.loc[rows["date"].dt.month.isin([6, 12]), "series_code"].unique()
    if len(old):
        msg = (
            f"The stored rows of {', '.join(old)} date half-years 1 June and "
            "1 December, as versions up to 0.2.0 did; they are now dated 1 January "
            "and 1 July. Delete these rows (or the file) and fetch the series again "
            "by its code, or take five months off their dates."
        )
        raise ValueError(msg)


def _period_dates(dates: list[str], frequency: str) -> pd.Series:
    """
    This function turns service timestamps into the tidy ``date`` of their frequency.

    Args:
        dates: The ``fechas`` of one series.
        frequency: Its ``codFrecuencia``.

    Returns:
        The dates (``datetime64[ns]``): the day for daily series and the
        first day of the period otherwise.
    """
    days = pd.to_datetime(
        pd.Series([first_day(d, frequency) for d in dates], dtype="object")
    )
    alias = _PERIOD_ALIASES.get(frequency)
    if alias is None or days.empty:
        return days.astype("datetime64[ns]")
    return days.dt.to_period(alias).dt.start_time.astype("datetime64[ns]")


def _to_tidy(payloads: list[dict[str, Any]]) -> pd.DataFrame:
    """
    This function builds the tidy frame from ``listaSeries`` objects.

    Args:
        payloads: One object per series.

    Returns:
        The tidy frame (see :meth:`BdEClient.get_observations`), one row per
        series and date.

    Raises:
        ValueError: If a series' ``fechas`` and ``valores`` differ in length.
    """
    frames: list[pd.DataFrame] = []
    for item in payloads:
        info = SeriesInfo.from_dict(item)
        dates = list(item.get("fechas") or [])
        values = list(item.get("valores") or [])
        if len(dates) != len(values):
            msg = f"Series {info.code}: {len(dates)} dates but {len(values)} values."
            raise ValueError(msg)
        _log.debug("Series %s: %d observations", info.code, len(dates))
        if not dates:
            continue
        frames.append(
            pd.DataFrame(
                {
                    "date": _period_dates(dates, info.frequency),
                    "series_code": info.code,
                    "description": info.description,
                    "value": pd.Series(values, dtype="object"),
                    "unit": info.units or info.symbol,
                }
            )
        )
    if not frames:
        return empty_tidy(TIDY_DIMS)
    frame = pd.concat(frames, ignore_index=True)
    # Yearly daily answers overlap by a day; keep each date once.
    frame = frame.drop_duplicates(subset=["series_code", "date"], keep="first")
    # wrapkit applies the shared column order, dtypes (a missing or blank unit
    # is <NA>, a null value NaN) and the sort by series code, then date.
    return tidy_frame(frame, TIDY_DIMS)


def _to_wide(frame: pd.DataFrame) -> pd.DataFrame:
    """
    This function pivots a tidy frame to ``date`` plus one column per series code.

    Args:
        frame: A tidy frame.

    Returns:
        The wide frame, sorted by date.
    """
    if frame.empty:
        return pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]")})
    wide = frame.pivot_table(
        index="date",
        columns="series_code",
        values="value",
        aggfunc="first",
        dropna=False,
    )
    wide.columns = [str(c) for c in wide.columns]
    return wide.reset_index()


def _load_existing(existing: pd.DataFrame | str | Path | None) -> pd.DataFrame:
    """
    This function reads the ``existing`` argument into a tidy frame.

    Args:
        existing: A tidy DataFrame, a CSV path, or ``None``.

    Returns:
        The stored rows in the tidy shape; an empty tidy frame for ``None``
        and for a missing or empty (zero-byte) file.

    Raises:
        ValueError: If a non-empty input lacks a tidy column.
    """
    like = empty_tidy(TIDY_DIMS)
    if existing is None:
        return like
    frame = read_existing(existing, like, value_cols=["value"])
    if frame.empty:
        return like
    missing = {"date", *TIDY_DIMS, "value"} - set(frame.columns)
    if missing:
        msg = f"existing data is missing required column(s): {sorted(missing)}"
        raise ValueError(msg)
    return tidy_frame(frame, TIDY_DIMS)
