"""
This module is the command-line interface for the :mod:`bde` package, powered by python-fire.

`Fire <https://github.com/google/python-fire>`_ turns the :class:`BdECLI`
class into a CLI: each public method becomes a subcommand and its parameters
become flags. ``--lang``, ``--log-level``, ``--log-file``,
``--requests-per-second``, ``--cache-dir`` and ``--no-cache`` are constructor
flags shared by every subcommand.

Examples:
    The latest value of two series::

        bde latest D_1NBAF472 D_DNBAD172

    Metadata (description, frequency, units, coverage)::

        bde metadata D_1NBAF472

    Observations to stdout, or to a CSV / Excel / Parquet file::

        bde observations D_1NBAF472 --start 2020
        bde observations D_1NBAF472 --rango 30M --wide
        bde to-csv euribor.csv D_1NBAF472 D_DNBAD172 --start 2024
        bde to-excel euribor.xlsx D_1NBAF472
        bde to-parquet euribor.parquet D_1NBAF472

    Keep a CSV up to date incrementally::

        bde update-csv rates.csv D_1NBAF472 D_DNBAD172

    Spanish descriptions, progress on stderr and a full debug log::

        bde --lang es latest D_1NBAF472 --log-level info --log-file bde.log
"""

from __future__ import annotations  # For postponed evaluation of annotations

from typing import TYPE_CHECKING, Any  # For type-checking imports and loose Fire values

import requests  # For the network errors printed as one line
from wrapkit.cli import (
    as_text,  # For bounds Fire parsed as numbers
    run,  # For running Fire with one-line errors
)
from wrapkit.log import (
    configure_logging,  # For the CLI's console and file handlers
    package_logger,  # For the package logger
)

from bde.client import (
    DEFAULT_LOOKBACK_DAYS,  # For the default look-back window
    BdEClient,  # For the client the commands call
)
from bde.exceptions import BdEError  # For the package error printed as one line

if TYPE_CHECKING:
    from wrapkit.cache import CacheDir  # For the type of the cache folder option

# The package logger (the client logs to it); the CLI attaches its handlers here.
_log = package_logger("bde")

# Marks the handlers the CLI installs, so reconfiguring replaces them instead of
# stacking duplicates.
_CLI_HANDLER_FLAG = "_bde_cli_handler"

# Boolean flags, pinned to ``True`` so a bare flag works in any position
# (``bde observations --wide D_1NBAF472``, ``bde --no-cache latest ...``).
_BOOL_FLAGS = ("wide", "no_cache")


def _codes(values: tuple[Any, ...]) -> list[str]:
    """
    This function flattens the positional series codes Fire hands over into a list of text.

    Fire reads ``bde latest A,B`` (or ``[A,B]``) as one tuple (list) argument
    rather than two codes, so nested tuples and lists are unpacked.

    Args:
        values: The positional codes, each a code or a tuple/list of codes.

    Returns:
        The codes, in order, as text.
    """
    flat: list[str] = []
    for value in values:
        if isinstance(value, (tuple, list)):
            flat.extend(str(v) for v in value)
        else:
            flat.append(str(value))
    return flat


def _lookback_days(value: Any) -> int:
    """
    This function validates the ``--lookback-days`` flag as a whole number of days.

    Args:
        value: What Fire parsed (an int, or text it could not read as one).

    Returns:
        The number of days.

    Raises:
        ValueError: If ``value`` is not a whole number.
    """
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    msg = f"--lookback-days must be a whole number of days, got {value!r}."
    raise ValueError(msg)


class BdECLI:
    """This class queries the Banco de España statistics web service from the command line."""

    def __init__(
        self,
        lang: str = "en",
        log_level: str = "WARNING",
        log_file: str | None = None,
        requests_per_second: float | None = None,
        cache_dir: str | None = None,
        no_cache: bool = False,
    ) -> None:
        """
        This method captures options shared by every subcommand and sets up logging.

        Args:
            lang: Language of descriptions and metadata (``en`` or ``es``).
            log_level: Console log threshold: ``DEBUG``, ``INFO``, ``WARNING``
                (default, quiet) or ``ERROR``. Log lines go to stderr, so command
                output on stdout stays clean.
            log_file: Append a full DEBUG log with timestamps to this file.
            requests_per_second: Request rate; default one per second, the
                most allowed. A slower rate is fine; a faster one is an error.
            cache_dir: Cache answers in this directory (off by default).
            no_cache: Do not use a cache, even with ``--cache-dir``.
        """
        configure_logging(
            _log, log_level, str(log_file) if log_file else None, flag=_CLI_HANDLER_FLAG
        )
        # Stored privately so Fire does not expose them as their own subcommands.
        self._lang = str(lang)
        self._requests_per_second = requests_per_second
        self._cache_dir = cache_dir
        self._no_cache = no_cache

    def _client(self) -> BdEClient:
        """
        This method builds a client configured with the shared options.

        Returns:
            A new :class:`BdEClient`.
        """
        cache_dir: CacheDir = None
        if self._cache_dir and not self._no_cache:
            cache_dir = str(self._cache_dir)
        return BdEClient(
            lang=self._lang,
            requests_per_second=self._requests_per_second,
            cache_dir=cache_dir,
        )

    def latest(self, *codes: str) -> str:
        """
        This method shows the latest value of one or more series as CSV text.

        Args:
            *codes: BdE series codes.

        Returns:
            One CSV row per series: code, short description, frequency, date,
            value, symbol and trend.
        """
        with self._client() as client:
            frame = client.latest_frame(_codes(codes))
        return frame.to_csv(index=False, date_format="%Y-%m-%d")

    def metadata(self, *codes: str) -> dict[str, str]:
        """
        This method shows the metadata of one or more series.

        Args:
            *codes: BdE series codes.

        Returns:
            A mapping of series code to a one-line summary: description,
            frequency, units, number of observations and coverage.
        """
        with self._client() as client:
            infos = client.get_metadata(_codes(codes))
        return {
            s.code: (
                f"{s.description} ({s.frequency_name}; {s.units or s.symbol}; "
                f"{s.n_observations} observations, {s.first_date} to {s.last_date})"
            )
            for s in infos
        }

    def observations(
        self,
        *codes: str,
        rango: str = "MAX",
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method fetches observations and returns them as CSV text (printed to stdout).

        Args:
            *codes: BdE series codes.
            rango: Range asked of the service: ``MAX`` (default), ``3M``,
                ``12M``, ``36M``, ``30M``, ``60M`` or a year.
            start: Optional lower date or period bound.
            end: Optional upper date or period bound (a period covers all of it).
            wide: Pivot to one column per series code.

        Returns:
            The observations rendered as CSV text.
        """
        with self._client() as client:
            frame = client.get_observations(
                _codes(codes),
                rango=as_text(rango),
                start=as_text(start),
                end=as_text(end),
                wide=wide,
            )
        return frame.to_csv(index=False, date_format="%Y-%m-%d")

    def to_csv(
        self,
        output: str,
        *codes: str,
        rango: str = "MAX",
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to a CSV file (``bde to-csv PATH CODES...``).

        Args:
            output: Destination CSV path.
            *codes: BdE series codes.
            rango: Range asked of the service (see ``observations``).
            start: Optional lower date or period bound.
            end: Optional upper date or period bound.
            wide: Pivot to one column per series code.

        Returns:
            A status line with the number of rows written.
        """
        with self._client() as client:
            rows = client.to_csv(
                output,
                _codes(codes),
                rango=as_text(rango),
                start=as_text(start),
                end=as_text(end),
                wide=wide,
            )
        return f"Wrote {rows} rows to {output}"

    def to_excel(
        self,
        output: str,
        *codes: str,
        rango: str = "MAX",
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to an Excel workbook (``bde to-excel PATH CODES...``).

        Args:
            output: Destination ``.xlsx`` path.
            *codes: BdE series codes.
            rango: Range asked of the service (see ``observations``).
            start: Optional lower date or period bound.
            end: Optional upper date or period bound.
            wide: Pivot to one column per series code.

        Returns:
            A status line with the number of rows written.
        """
        with self._client() as client:
            rows = client.to_excel(
                output,
                _codes(codes),
                rango=as_text(rango),
                start=as_text(start),
                end=as_text(end),
                wide=wide,
            )
        return f"Wrote {rows} rows to {output}"

    def to_parquet(
        self,
        output: str,
        *codes: str,
        rango: str = "MAX",
        start: str | None = None,
        end: str | None = None,
        wide: bool = False,
    ) -> str:
        """
        This method writes observations to a Parquet file (``bde to-parquet PATH CODES...``).

        Args:
            output: Destination ``.parquet`` path.
            *codes: BdE series codes.
            rango: Range asked of the service (see ``observations``).
            start: Optional lower date or period bound.
            end: Optional upper date or period bound.
            wide: Pivot to one column per series code.

        Returns:
            A status line naming the file written.
        """
        with self._client() as client:
            path = client.to_parquet(
                output,
                _codes(codes),
                rango=as_text(rango),
                start=as_text(start),
                end=as_text(end),
                wide=wide,
            )
        return f"Wrote {path}"

    def update_csv(
        self,
        path: str,
        *codes: str,
        lookback_days: int = DEFAULT_LOOKBACK_DAYS,
    ) -> str:
        """
        This method incrementally updates a tidy CSV in place.

        Args:
            path: The CSV to create or extend.
            *codes: Series to refresh; defaults to those already in the file.
            lookback_days: Days before each series' last stored date that are
                re-checked for revisions.

        Returns:
            A status line with the number of observations added or revised.
        """
        wanted = _codes(codes) or None
        days = _lookback_days(lookback_days)
        with self._client() as client:
            changed = client.update_csv(path, wanted, lookback_days=days)
        return f"Added or revised {len(changed)} observations in {path}"

    def new_observations(self, existing: str, *codes: str) -> str:
        """
        This method prints (as CSV) only the observations newer than those in a CSV.

        Args:
            existing: A CSV previously written by this library.
            *codes: Series to check; defaults to those already in the file.

        Returns:
            The missing observations rendered as CSV text.
        """
        wanted = _codes(codes) or None
        with self._client() as client:
            new_rows = client.new_observations(existing, wanted)
        return new_rows.to_csv(index=False, date_format="%Y-%m-%d")


def main(argv: list[str] | None = None) -> Any:
    """
    This function is the entry point for the ``bde`` console script.

    Args:
        argv: Optional argument list; defaults to ``sys.argv`` when ``None``.
            Passing a list lets tests drive the CLI without touching argv.

    Returns:
        Whatever the invoked subcommand returns (also printed by Fire).

    Raises:
        SystemExit: With code 1 after printing a concise message for an expected
            error (service failure, network failure, unknown series code,
            invalid arguments, an output path that cannot be written).
    """  # ruff: ignore[extraneous-docstring-exception] - raised by wrapkit's run
    return run(
        BdECLI,
        name="bde",
        logger=_log,
        expected=(BdEError, ValueError, requests.RequestException, OSError),
        argv=argv,
        bool_flags=_BOOL_FLAGS,
    )


def cli() -> None:
    """
    This function runs the ``bde`` console script (and ``python -m bde``).

    The console-script wrapper passes the entry point's return value to
    ``sys.exit``, which would print a command's output a second time, to
    stderr, and exit with status 1. Fire has already printed it, so it is
    dropped here and a successful command exits 0.
    """
    main()
