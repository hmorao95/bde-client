"""Tests for :class:`bde.BdEClient`: requests, errors, parsing and the tidy shape."""

from __future__ import annotations

import datetime as dt

import pandas as pd
import polars as pl
import pytest
import requests
import responses

from bde import BdEClient, BdEHTTPError, LatestValue, SeriesInfo, SeriesNotFoundError
from bde.client import RANGES, TIDY_DIMS, _normalise_codes, _normalise_rango
from tests.conftest import (
    BASE,
    DEBT,
    DEFICIT,
    EURIBOR_1Y,
    EURIBOR_3M,
    GOODS,
    add_route,
    lista,
    load,
)

# --------------------------------------------------------------------------- #
# Construction and arguments
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("lang", ["en", "ES", " es "])
def test_language_is_normalised(lang):
    """``lang`` is case-insensitive and stripped."""
    assert BdEClient(lang=lang, cache_dir=None).lang == lang.strip().lower()


def test_unknown_language_raises():
    """Only English and Spanish exist."""
    with pytest.raises(ValueError, match="lang must be one of en, es"):
        BdEClient(lang="fr")


def test_context_manager_closes_owned_session(monkeypatch):
    """Leaving the ``with`` block closes the session the client created."""
    closed: list[bool] = []
    client = BdEClient(cache_dir=None)
    monkeypatch.setattr(client._session, "close", lambda: closed.append(True))
    with client:
        pass
    assert closed == [True]


def test_borrowed_session_is_left_open(monkeypatch):
    """A session passed in belongs to the caller and is not closed."""
    session = requests.Session()
    closed: list[bool] = []
    monkeypatch.setattr(session, "close", lambda: closed.append(True))
    with BdEClient(session=session, cache_dir=None):
        pass
    assert closed == []


def test_repr_shows_language_and_timeout():
    """``repr`` names the language and the timeout."""
    assert repr(BdEClient(lang="es", timeout=5)) == "BdEClient(lang='es', timeout=5)"


def test_throttle_is_shared_by_host_and_port():
    """Clients of one host share a budget; the port is part of the host."""
    assert BdEClient()._throttle_key() == "app.bde.es"
    local = BdEClient(base_url="http://localhost:8080/api/")
    assert local.base_url == "http://localhost:8080/api"
    assert local._throttle_key() == "localhost:8080"


@responses.activate
def test_user_agent_of_a_callers_session_is_kept():
    """A caller's own User-Agent is kept; requests' stock one is replaced."""
    add_route("favoritas", "favoritas_en")
    add_route("favoritas", "favoritas_en")
    session = requests.Session()
    session.headers["User-Agent"] = "custom/1.0"
    BdEClient(session=session).get_latest(EURIBOR_1Y)
    BdEClient().get_latest(EURIBOR_1Y)
    assert responses.calls[0].request.headers["User-Agent"] == "custom/1.0"
    agent = responses.calls[1].request.headers["User-Agent"]
    assert agent.startswith("Mozilla/5.0 (compatible; bde-client/")


@responses.activate
def test_connection_error_keeps_its_type(client):
    """A dropped connection, once retries are spent, keeps its requests type."""
    for _ in range(5):
        responses.get(f"{BASE}/favoritas", body=requests.ConnectionError("down"))
    with pytest.raises(requests.ConnectionError, match="down"):
        client.get_latest(EURIBOR_1Y)
    assert len(responses.calls) == 5


@pytest.mark.parametrize(
    ("codes", "expected"),
    [
        ("A", ["A"]),
        ("A, B ,A", ["A", "B"]),
        (["A", " B", "A"], ["A", "B"]),
        (("X#1",), ["X#1"]),
    ],
)
def test_codes_are_normalised(codes, expected):
    """Codes are split on commas, stripped and de-duplicated in order."""
    assert _normalise_codes(codes) == expected


@pytest.mark.parametrize("codes", ["", " , ", []])
def test_no_codes_raises(codes):
    """At least one code is required."""
    with pytest.raises(ValueError, match="at least one"):
        _normalise_codes(codes)


@pytest.mark.parametrize(
    ("rango", "expected"),
    [(None, None), ("max", "MAX"), ("30m", "30M"), (2024, "2024"), (" 36M ", "36M")],
)
def test_rango_is_normalised(rango, expected):
    """Period codes are upper-cased (the service is case-sensitive)."""
    assert _normalise_rango(rango) == expected


@pytest.mark.parametrize("rango", ["24M", "20245", "all", 99])
def test_bad_rango_raises(rango):
    """Unknown period codes fail before any request."""
    with pytest.raises(ValueError, match="rango must be"):
        _normalise_rango(rango)


def test_ranges_match_the_documentation():
    """The documented period codes."""
    assert RANGES == ("3M", "12M", "36M", "30M", "60M", "MAX")


# --------------------------------------------------------------------------- #
# Latest values (favoritas)
# --------------------------------------------------------------------------- #


@responses.activate
def test_get_latest(client):
    """The latest values are parsed, in the requested order."""
    add_route(
        "favoritas",
        "favoritas_en",
        params={"idioma": "en", "series": f"{EURIBOR_3M},{EURIBOR_1Y}"},
    )
    latest = client.get_latest([EURIBOR_3M, EURIBOR_1Y])

    assert [v.code for v in latest] == [EURIBOR_3M, EURIBOR_1Y]
    one_year = latest[1]
    assert isinstance(one_year, LatestValue)
    assert one_year.short_description == "One-year Euribor"
    assert one_year.frequency == "M"
    assert one_year.date == dt.date(2026, 11, 1)
    assert one_year.value == pytest.approx(1.334)
    assert one_year.symbol == "%"
    assert one_year.trend == "+"
    assert one_year.decimals == 3


@responses.activate
def test_get_latest_reports_unknown_codes(client):
    """An unknown code (HTTP 200, ``errNum`` 404 entry) raises."""
    add_route("favoritas", "favoritas_missing")
    with pytest.raises(SeriesNotFoundError) as info:
        client.get_latest(f"{EURIBOR_1Y},NOPE_XYZ")
    assert info.value.codes == ("NOPE_XYZ",)
    assert "NOPE_XYZ" in str(info.value)


@responses.activate
def test_latest_frame(client):
    """The latest values as a frame, one row per series."""
    add_route("favoritas", "favoritas_en")
    frame = client.latest_frame([EURIBOR_1Y, EURIBOR_3M])

    assert frame.columns.tolist() == [
        "series_code",
        "description",
        "frequency",
        "date",
        "value",
        "symbol",
        "trend",
    ]
    assert frame["series_code"].tolist() == [EURIBOR_1Y, EURIBOR_3M]
    assert frame["date"].tolist() == [
        pd.Timestamp("2026-11-01"),
        pd.Timestamp("2026-12-10"),
    ]
    assert frame["value"].dtype == "float64"


# --------------------------------------------------------------------------- #
# Requests: encoding, gzip, errors
# --------------------------------------------------------------------------- #


@responses.activate
def test_special_characters_are_percent_encoded(client):
    """``#`` goes out as ``%23``, ``%`` as ``%25`` and the comma as ``%2C``."""
    add_route("favoritas", "favoritas_en")
    client.get_latest(["A#1", "B%2"])

    url = str(responses.calls[0].request.url)
    assert "series=A%231%2CB%252" in url
    assert "idioma=en" in url


@responses.activate
def test_gzip_answers_are_decoded(client):
    """The service answers with ``Content-Encoding: gzip``; it is decoded."""
    add_route("favoritas", "favoritas_en")
    latest = client.get_latest([EURIBOR_1Y, EURIBOR_3M])

    answer = responses.calls[0].response
    assert isinstance(answer, requests.Response)
    assert answer.headers["Content-Encoding"] == "gzip"
    assert latest[0].value == pytest.approx(1.334)


@responses.activate
def test_accents_survive_gzip(client):
    """UTF-8 text such as Spanish accents decodes correctly."""
    add_route(
        "listaSeries", "lista_euribor_30m_es", params=lista(EURIBOR_1Y, idioma="es")
    )
    spanish = BdEClient(lang="es", cache_dir=None)
    info = spanish.get_metadata(EURIBOR_1Y)[0]

    assert info.description == "Euribor a un año"
    assert info.units == "Porcentaje"
    assert info.source == "Fuente de prueba (inventada)"


@responses.activate
def test_unknown_series_raises_series_not_found(client):
    """The 412 answer naming an unknown code becomes SeriesNotFoundError."""
    add_route("listaSeries", "error_series_missing", status=412)
    with pytest.raises(SeriesNotFoundError) as info:
        client.get_metadata("NOPE_XYZ")
    assert info.value.codes == ("NOPE_XYZ",)


@responses.activate
def test_other_validation_errors_raise_http_error(client):
    """Other 412 answers carry the service's message."""
    add_route("listaSeries", "error_range", status=412)
    with pytest.raises(BdEHTTPError) as info:
        client.get_series_raw(EURIBOR_3M, rango="60M")
    assert info.value.status_code == 412
    assert info.value.detail == "El rango MAX no es correcto"
    assert "[412]" in str(info.value)


@responses.activate
def test_html_error_page_raises_http_error(client):
    """A 400 HTML page is reported with a short slice of its text."""
    responses.get(
        f"{BASE}/listaSeries",
        body="<html><head><title>Banco de Espa&ntilde;a</title></head>\n<body>Error</body></html>",
        status=400,
        content_type="text/html",
    )
    with pytest.raises(BdEHTTPError) as info:
        client.get_metadata(EURIBOR_1Y)
    assert info.value.status_code == 400
    assert "Error" in info.value.detail
    assert "\n" not in info.value.detail


@responses.activate
def test_error_without_message(client):
    """A JSON error body without messages still raises cleanly."""
    add_route("listaSeries", {"errNum": 500}, status=404)
    with pytest.raises(BdEHTTPError, match=r"\[404\]$"):
        client.get_metadata(EURIBOR_1Y)


@responses.activate
def test_non_json_success_raises(client):
    """A 200 answer that is not JSON is a ValueError."""
    responses.get(f"{BASE}/favoritas", body="<html></html>", status=200)
    with pytest.raises(ValueError, match="not JSON"):
        client.get_latest(EURIBOR_1Y)


@responses.activate
def test_unexpected_shape_raises(client):
    """A JSON object where a list is expected is a ValueError."""
    add_route("favoritas", {"serie": EURIBOR_1Y})
    with pytest.raises(ValueError, match="expected a list of objects"):
        client.get_latest(EURIBOR_1Y)


@responses.activate
def test_transient_errors_are_retried(client, sleeps):
    """A 503 is retried, then the answer is used."""
    responses.get(f"{BASE}/favoritas", status=503)
    add_route("favoritas", "favoritas_en")

    assert len(client.get_latest([EURIBOR_1Y, EURIBOR_3M])) == 2
    assert len(responses.calls) == 2


# --------------------------------------------------------------------------- #
# Metadata
# --------------------------------------------------------------------------- #


@responses.activate
def test_get_metadata(client):
    """Metadata comes from one listaSeries request with the default range."""
    add_route("listaSeries", "lista_goods_2024_en", params=lista(GOODS))
    info = client.get_metadata(GOODS)[0]

    assert isinstance(info, SeriesInfo)
    assert info.code == GOODS
    assert info.description == "BP. Goods. Balance"
    assert info.frequency == "Q"
    assert info.frequency_name == "quarterly"
    assert info.symbol == "M€"  # sent as "M&euro;"
    assert info.units == "Millions of euros"
    assert info.n_observations == 134
    assert info.first_date == dt.date(1993, 1, 1)
    assert info.last_date == dt.date(2026, 4, 1)
    assert info.source == "Test source (made up)"
    assert any(link.endswith(".xlsx") for link in info.links)


@responses.activate
def test_get_metadata_keeps_requested_order(client):
    """Several codes come back in the order asked for."""
    add_route("listaSeries", "lista_debt_deficit_2024_en")
    infos = client.get_metadata([DEFICIT, DEBT])
    assert [i.code for i in infos] == [DEFICIT, DEBT]


# --------------------------------------------------------------------------- #
# Observations
# --------------------------------------------------------------------------- #


@responses.activate
def test_observations_tidy_shape(client):
    """A monthly series in the tidy shape, oldest first."""
    add_route("listaSeries", "lista_euribor_max_en", params=lista(EURIBOR_1Y, "MAX"))
    frame = client.get_observations(EURIBOR_1Y)

    assert frame.columns.tolist() == ["date", *TIDY_DIMS, "value", "unit"]
    assert str(frame["date"].dtype) == "datetime64[ns]"
    assert frame["series_code"].dtype == "string"
    assert frame["value"].dtype == "float64"
    assert len(frame) == 335
    first, last = frame.iloc[0], frame.iloc[-1]
    assert first["date"] == pd.Timestamp("1999-01-01")
    assert first["value"] == pytest.approx(1.000)
    assert last["date"] == pd.Timestamp("2026-11-01")
    assert last["value"] == pytest.approx(1.334)
    assert last["description"] == "One-year Euribor"
    assert last["unit"] == "Rate"


@responses.activate
def test_observations_quarterly_dates_are_quarter_starts(client):
    """Quarterly dates are the first day of the quarter."""
    add_route("listaSeries", "lista_goods_2024_en", params=lista(GOODS, "2024"))
    frame = client.get_observations(GOODS, rango=2024)

    assert frame["date"].dt.strftime("%Y-%m-%d").tolist() == [
        "2024-01-01",
        "2024-04-01",
        "2024-07-01",
        "2024-10-01",
    ]
    assert frame["value"].tolist() == [-760.0, -750.0, -740.0, -730.0]
    assert set(frame["unit"]) == {"Millions of euros"}


@responses.activate
def test_observations_several_series_sorted_by_code(client):
    """Several series stack, sorted by series code then date."""
    add_route(
        "listaSeries",
        "lista_debt_deficit_2024_en",
        params=lista(f"{DEFICIT},{DEBT}", "2024"),
    )
    frame = client.get_observations([DEFICIT, DEBT], rango="2024")

    assert frame["series_code"].tolist() == [DEBT] * 4 + [DEFICIT] * 4
    assert frame.groupby("series_code")["date"].is_monotonic_increasing.all()


@responses.activate
def test_unit_falls_back_to_symbol(client):
    """Without a "Units" entry the symbol is the unit."""
    payload = load("lista_goods_2024_en")
    payload[0]["informacion"] = [
        i for i in payload[0]["informacion"] if i["titulo"] != "Units"
    ]
    add_route("listaSeries", payload)
    frame = client.get_observations(GOODS, rango="2024")
    assert set(frame["unit"]) == {"M€"}


@responses.activate
def test_daily_max_is_assembled_year_by_year(client):
    """Daily series refuse MAX: the client fetches one year per request."""
    add_route("listaSeries", "error_range", params=lista(EURIBOR_3M, "MAX"), status=412)
    add_route(
        "favoritas", "favoritas_daily", params={"idioma": "en", "series": EURIBOR_3M}
    )
    add_route(
        "listaSeries", "lista_euribor3m_2026_en", params=lista(EURIBOR_3M, "2026")
    )
    add_route(
        "listaSeries", "lista_euribor3m_1999_en", params=lista(EURIBOR_3M, "1999")
    )
    add_route(
        "listaSeries", "lista_euribor3m_1998_en", params=lista(EURIBOR_3M, "1998")
    )

    frame = client.get_observations(EURIBOR_3M, start="1998", end="1999")

    # MAX (refused), favoritas, then the latest year (which names the first
    # year), then 1999 and 1998 only: start and end bound the loop.
    assert len(responses.calls) == 5
    assert "favoritas" in str(responses.calls[1].request.url)
    # 1998-12-31 is in both the 1998 and 1999 answers but kept once.
    assert frame["date"].is_unique
    assert len(frame) == 263
    assert frame["date"].min() == pd.Timestamp("1998-12-30")
    assert frame["date"].max() == pd.Timestamp("1999-12-31")
    # Days without a value (holidays) are kept as NaN.
    assert frame["value"].isna().sum() == 10


@responses.activate
def test_mixed_frequencies_with_max(client):
    """Non-daily series take one MAX request; daily ones are fetched by year."""
    add_route(
        "listaSeries",
        "error_range",
        params=lista(f"{EURIBOR_3M},{EURIBOR_1Y}", "MAX"),
        status=412,
    )
    add_route("favoritas", "favoritas_en")
    add_route("listaSeries", "lista_euribor_max_en", params=lista(EURIBOR_1Y, "MAX"))
    add_route(
        "listaSeries", "lista_euribor3m_2026_en", params=lista(EURIBOR_3M, "2026")
    )

    frame = client.get_observations([EURIBOR_3M, EURIBOR_1Y], start="2026-12")

    assert len(responses.calls) == 4
    assert set(frame["series_code"]) == {EURIBOR_3M}
    assert frame["date"].min() == pd.Timestamp("2026-12-01")


@responses.activate
def test_get_series_raw_assembles_daily(client):
    """The raw objects of a daily MAX hold every year, newest first."""
    add_route("listaSeries", "error_range", params=lista(EURIBOR_3M, "MAX"), status=412)
    add_route("favoritas", "favoritas_daily")
    payload = load("lista_euribor3m_2026_en")
    payload[0]["fechaInicio"] = "2025-01-02T09:15:00Z"
    add_route("listaSeries", payload, params=lista(EURIBOR_3M, "2026"))
    older = load("lista_euribor3m_1999_en")
    add_route("listaSeries", older, params=lista(EURIBOR_3M, "2025"))

    raw = client.get_series_raw(EURIBOR_3M)

    assert len(raw) == 1
    assert len(raw[0]["fechas"]) == 247 + 262
    assert raw[0]["fechas"][0] == "2026-12-10T09:15:00Z"


@responses.activate
def test_max_errors_other_than_the_range_propagate(client):
    """Only the refused-range answer triggers the daily fallback."""
    add_route("listaSeries", "error_series_missing", status=412)
    with pytest.raises(SeriesNotFoundError):
        client.get_observations("NOPE_XYZ")
    add_route("listaSeries", {"errNum": 500, "errMsgDebug": "rango"}, status=500)
    with pytest.raises(BdEHTTPError):
        BdEClient(cache_dir=None, requests_per_second=None).get_series_raw(EURIBOR_1Y)


@responses.activate
def test_get_series_raw_passes_the_range(client):
    """A period code goes to the service unchanged (upper-cased)."""
    add_route("listaSeries", "lista_euribor_30m_en", params=lista(EURIBOR_1Y, "30M"))
    raw = client.get_series_raw(EURIBOR_1Y, rango="30m")
    assert len(raw[0]["fechas"]) == 31


@responses.activate
def test_default_range(client):
    """``rango=None`` leaves the parameter out."""
    add_route("listaSeries", "lista_euribor_30m_en", params=lista(EURIBOR_1Y))
    frame = client.get_observations(EURIBOR_1Y, rango=None)
    assert len(frame) == 31


@pytest.mark.parametrize(
    ("start", "end", "first", "last", "rows"),
    [
        ("2025", None, "2025-01-01", "2026-11-01", 23),
        (None, "2025", "2024-05-01", "2025-12-01", 20),
        ("2025-Q2", "2025-Q3", "2025-04-01", "2025-09-01", 6),
        ("2025-06", "2025-06", "2025-06-01", "2025-06-01", 1),
        ("2025-05-15", "2025-07-01", "2025-06-01", "2025-07-01", 2),
    ],
)
@responses.activate
def test_date_bounds(client, start, end, first, last, rows):
    """A period bound covers the whole period; a full date is inclusive."""
    add_route("listaSeries", "lista_euribor_30m_en")
    frame = client.get_observations(EURIBOR_1Y, rango="30M", start=start, end=end)

    assert len(frame) == rows
    assert frame["date"].min() == pd.Timestamp(first)
    assert frame["date"].max() == pd.Timestamp(last)


def test_bad_bound_raises(client):
    """A bound that is not a date fails before any request."""
    with pytest.raises(ValueError, match="Cannot parse"):
        client.get_observations(EURIBOR_1Y, start="soon")


@responses.activate
def test_wide(client):
    """``wide=True`` gives one column per series code."""
    add_route("listaSeries", "lista_debt_deficit_2024_en")
    frame = client.get_observations([DEBT, DEFICIT], rango="2024", wide=True)

    assert frame.columns.tolist() == ["date", DEBT, DEFICIT]
    assert len(frame) == 4
    assert frame.loc[frame["date"] == "2024-10-01", DEBT].item() == pytest.approx(61.9)


@responses.activate
def test_wide_empty(client):
    """An empty result pivots to a bare date column."""
    add_route("listaSeries", "lista_euribor_30m_en")
    frame = client.get_observations(EURIBOR_1Y, rango="30M", start="2030", wide=True)
    assert frame.columns.tolist() == ["date"]
    assert frame.empty


@responses.activate
def test_as_polars(client):
    """``as_polars=True`` returns a polars frame."""
    add_route("listaSeries", "lista_goods_2024_en")
    frame = client.get_observations(GOODS, rango="2024", as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.columns == ["date", "series_code", "description", "value", "unit"]
    assert frame.height == 4


@responses.activate
def test_series_without_observations(client):
    """A series with no dates gives an empty tidy frame."""
    payload = load("lista_goods_2024_en")
    payload[0]["fechas"], payload[0]["valores"] = [], []
    add_route("listaSeries", payload)
    frame = client.get_observations(GOODS, rango="2024")

    assert frame.empty
    assert frame.columns.tolist() == ["date", *TIDY_DIMS, "value", "unit"]


@responses.activate
def test_mismatched_dates_and_values_raise(client):
    """A malformed answer (dates and values differ in length) is an error."""
    payload = load("lista_goods_2024_en")
    payload[0]["valores"] = payload[0]["valores"][:2]
    add_route("listaSeries", payload)
    with pytest.raises(ValueError, match="4 dates but 2 values"):
        client.get_observations(GOODS, rango="2024")


@responses.activate
def test_bad_date_raises(client):
    """A date that is not ISO is reported."""
    payload = load("lista_goods_2024_en")
    payload[0]["fechas"][0] = "Q4 2024"
    add_route("listaSeries", payload)
    with pytest.raises(ValueError, match="Unexpected date"):
        client.get_observations(GOODS, rango="2024")
