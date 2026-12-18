"""
This module holds the typed data models for the BdE statistics web service.

These are thin, immutable views over the JSON the service returns. Each model
keeps the raw payload in :attr:`raw` so callers can reach fields that are not
surfaced as attributes. Text is HTML-unescaped (the service sends symbols such
as ``M&euro;``).
"""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For the dates of the records
import html  # For unescaping the service's HTML entities
import re  # For the link pattern in the metadata
from dataclasses import dataclass, field  # For the frozen records
from typing import Any  # For the raw JSON payloads

# Frequency codes of ``codFrecuencia`` and their names.
FREQUENCIES = {"D": "daily", "M": "monthly", "Q": "quarterly", "A": "annual"}

# ``informacion`` titles (English and Spanish) of the fields surfaced as
# attributes of :class:`SeriesInfo`.
_UNITS_TITLES = ("Units", "Unidades")
_SOURCE_TITLES = ("Source", "Fuente")
_COUNT_TITLES = ("Number of observations", "Número de observaciones")

# The links in an ``informacion`` entry, e.g. the related PDF table or Excel file.
_HREF = re.compile(r"""href\s*=\s*['"]([^'"]+)['"]""", re.IGNORECASE)


def api_date(value: str) -> dt.date:
    """
    This function reads a service timestamp such as ``2026-11-01T09:15:00Z`` as a date.

    Every timestamp carries the same morning time of day (09:15 or 08:15 UTC,
    depending on daylight saving), so the calendar date is the leading
    ``YYYY-MM-DD``. For monthly, quarterly and annual series it is already the
    first day of the period.

    Args:
        value: The timestamp text.

    Returns:
        The calendar date.

    Raises:
        ValueError: If ``value`` does not start with an ISO date.
    """
    try:
        return dt.date.fromisoformat(str(value)[:10])
    except ValueError as exc:
        msg = f"Unexpected date in BdE response: {value!r}"
        raise ValueError(msg) from exc


def _text(value: object) -> str:
    """
    This function returns ``value`` as unescaped text (``None`` becomes ``""``).

    Args:
        value: A JSON string (or ``None``).

    Returns:
        The text with HTML entities such as ``&euro;`` resolved.
    """
    return html.unescape(str(value)) if value is not None else ""


def _lookup(info: dict[str, str], titles: tuple[str, ...]) -> str | None:
    """
    This function returns the first ``informacion`` entry whose title is one of ``titles``.

    Args:
        info: The entries as ``{title: description}``.
        titles: Accepted titles, in either language.

    Returns:
        The description, or ``None`` when no title matches.
    """
    return next((info[t] for t in titles if t in info), None)


def _count(text: str | None) -> int | None:
    """
    This function parses an observation count such as ``"10.208"`` or ``"335"``.

    The English answer writes thousands with a dot (``10.208``), so every dot
    and comma is a separator, never a decimal point.

    Args:
        text: The count as the service writes it.

    Returns:
        The count, or ``None`` when it is missing or not a number.
    """
    digits = (text or "").replace(".", "").replace(",", "").strip()
    return int(digits) if digits.isdigit() else None


@dataclass(frozen=True, slots=True)
class LatestValue:
    """This class holds the latest published value of one series (``favoritas`` request)."""

    code: str
    short_description: str
    frequency: str
    decimals: int | None
    symbol: str
    trend: str
    date: dt.date
    value: float | None
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LatestValue:
        """
        This method builds a :class:`LatestValue` from one ``favoritas`` entry.

        Args:
            data: One object of the ``favoritas`` answer.

        Returns:
            The parsed value.
        """
        value = data.get("valor")
        decimals = data.get("decimales")
        return cls(
            code=str(data["serie"]),
            short_description=_text(data.get("descripcionCorta")),
            frequency=str(data.get("codFrecuencia", "")),
            decimals=int(decimals) if decimals is not None else None,
            symbol=_text(data.get("simbolo")),
            # "+" (up), "-" (down) or "=" (unchanged) on the previous period.
            trend=str(data.get("tendencia", "")),
            date=api_date(data["fechaValor"]),
            value=float(value) if value is not None else None,
            raw=data,
        )


@dataclass(frozen=True, slots=True)
class SeriesInfo:
    """This class holds the metadata describing one BdE series (``listaSeries`` request)."""

    code: str
    description: str
    short_description: str
    frequency: str
    decimals: int | None
    symbol: str
    units: str | None
    source: str | None
    n_observations: int | None
    first_date: dt.date | None
    last_date: dt.date | None
    info: dict[str, str] = field(default_factory=dict)
    links: tuple[str, ...] = ()
    raw: dict[str, Any] = field(repr=False, default_factory=dict)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SeriesInfo:
        """
        This method builds a :class:`SeriesInfo` from one ``listaSeries`` entry.

        The ``informacion`` list (title and description pairs, the web app's
        Information tab) becomes :attr:`info`; the units, source and number of
        observations are read from it in either language, and the links it
        holds (the related PDF table and Excel file) become :attr:`links`.

        Args:
            data: One object of the ``listaSeries`` answer.

        Returns:
            The parsed metadata.
        """
        info: dict[str, str] = {}
        links: list[str] = []
        for entry in data.get("informacion") or []:
            title = _text(entry.get("titulo"))
            text = _text(entry.get("descripcion"))
            info[title] = text
            links.extend(_HREF.findall(text))
        decimals = data.get("decimales")
        first, last = data.get("fechaInicio"), data.get("fechaFin")
        return cls(
            code=str(data["serie"]),
            description=_text(data.get("descripcion")),
            short_description=_text(data.get("descripcionCorta")),
            frequency=str(data.get("codFrecuencia", "")),
            decimals=int(decimals) if decimals is not None else None,
            symbol=_text(data.get("simbolo")),
            units=_lookup(info, _UNITS_TITLES),
            source=_lookup(info, _SOURCE_TITLES),
            n_observations=_count(_lookup(info, _COUNT_TITLES)),
            first_date=api_date(first) if first else None,
            last_date=api_date(last) if last else None,
            info=info,
            links=tuple(links),
            raw=data,
        )

    @property
    def frequency_name(self) -> str:
        """This method returns the frequency in words (``"monthly"``), or the raw code if unknown."""
        return FREQUENCIES.get(self.frequency, self.frequency)
