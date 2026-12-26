"""This module tests the data models built from recorded answers."""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For the expected dates

import pytest  # For parameters and raised errors

from bde.models import (
    FREQUENCIES,  # For the frequency codes
    LatestValue,  # For the latest-value record
    SeriesInfo,  # For the series metadata record
    _count,  # For parsing observation counts
    api_date,  # For reading service timestamps
    first_day,  # For the first day of a period
)
from tests.conftest import (
    EURIBOR_1Y,  # For the one-year Euribor code
    EURIBOR_3M,  # For the three-month Euribor code
    load,  # For loading a recorded answer
)


def test_api_date_takes_the_calendar_day():
    """This function checks that the time of day (09:15 or 08:15 UTC) is dropped."""
    assert api_date("2026-10-01T08:15:00Z") == dt.date(2026, 10, 1)
    assert api_date("2026-11-01T09:15:00Z") == dt.date(2026, 11, 1)


def test_api_date_rejects_other_text():
    """This function checks that text that does not start with an ISO date raises."""
    with pytest.raises(ValueError, match="Unexpected date"):
        api_date("Nov 2026")


@pytest.mark.parametrize(
    ("day", "frequency", "expected"),
    [
        ("2025-06-01", "S", dt.date(2025, 1, 1)),
        ("2025-12-01", "S", dt.date(2025, 7, 1)),
        ("2025-01-01", "S", dt.date(2025, 1, 1)),
        ("2025-07-01", "S", dt.date(2025, 7, 1)),
        ("2025-06-01", "M", dt.date(2025, 6, 1)),
        ("2025-12-31", "D", dt.date(2025, 12, 31)),
    ],
)
def test_first_day_of_a_half_year(day, frequency, expected):
    """This function checks that a half-year begins in January or July; other dates are kept."""
    assert first_day(f"{day}T09:15:00Z", frequency) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("335", 335),
        ("10.208", 10208),
        ("1,234", 1234),
        ("", None),
        (None, None),
        ("n/a", None),
    ],
)
def test_count(text, expected):
    """This function checks that observation counts use dots or commas as thousands separators."""
    assert _count(text) == expected


def test_latest_value_from_dict():
    """This function checks that a ``favoritas`` entry maps to a LatestValue."""
    entry = load("favoritas_en")[1]
    value = LatestValue.from_dict(entry)

    assert value.code == EURIBOR_3M
    assert value.frequency == "D"
    assert value.date == dt.date(2026, 12, 10)
    assert value.raw is entry


def test_latest_value_tolerates_missing_value():
    """This function checks that a null value and missing decimals stay ``None``."""
    entry = dict(load("favoritas_en")[0], valor=None)
    del entry["decimales"]
    value = LatestValue.from_dict(entry)
    assert value.value is None
    assert value.decimals is None


def test_series_info_english():
    """This function checks that the English ``informacion`` titles are read."""
    info = SeriesInfo.from_dict(load("lista_euribor_30m_en")[0])

    assert info.code == EURIBOR_1Y
    assert info.units == "Rate"
    assert info.n_observations == 335
    assert info.info["Name"] == "One-year Euribor"
    assert info.info["Notes"] == "Made-up note for the tests."
    assert info.links == (
        "https://www.bde.es/webbe/en/estadisticas/compartido/datos/pdf/a1901e.pdf",
        "https://www.bde.es/webbe/es/estadisticas/compartido/datos/xlsx/be1901.xlsx",
    )
    assert info.frequency_name == "monthly"


def test_series_info_spanish():
    """This function checks that the Spanish titles are read too."""
    info = SeriesInfo.from_dict(load("lista_euribor_30m_es")[0])

    assert info.units == "Porcentaje"
    assert info.n_observations == 335
    assert info.source is not None
    assert info.source == "Fuente de prueba (inventada)"


def test_series_info_daily_count_has_thousands_separator():
    """This function checks that the daily series' count reads "10.208" in English."""
    info = SeriesInfo.from_dict(load("lista_euribor3m_2026_en")[0])
    assert info.n_observations is not None
    assert info.n_observations > 10_000


def test_series_info_minimal():
    """This function checks that missing optional fields default sensibly."""
    info = SeriesInfo.from_dict({"serie": "X", "codFrecuencia": "W"})

    assert not info.description
    assert info.units is None
    assert info.first_date is None
    assert info.decimals is None
    assert info.info == {}
    assert info.frequency_name == "W"


def test_frequencies():
    """This function checks the documented frequency codes."""
    assert FREQUENCIES == {
        "D": "daily",
        "M": "monthly",
        "Q": "quarterly",
        "S": "half-yearly",
        "A": "annual",
    }
