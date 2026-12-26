"""This module tests :class:`bde.BdEClient`: requests, errors, parsing and the tidy shape."""

from __future__ import annotations  # For postponed evaluation of annotations

import datetime as dt  # For the expected dates

import pandas as pd  # For the expected timestamps
import polars as pl  # For checking the polars frame
import pytest  # For parameters and raised errors
import requests  # For sessions and connection errors
import responses  # For mocking the service

from bde import (
    BdEClient,  # For the client under test
    BdEHTTPError,  # For the HTTP error
    LatestValue,  # For the latest-value record
    SeriesInfo,  # For the series metadata record
    SeriesNotFoundError,  # For the unknown-series error
)
from bde.client import (
    RANGES,  # For the documented period codes
    TIDY_DIMS,  # For the tidy dimensions
    _normalise_codes,  # For the code argument helper
    _normalise_rango,  # For the period argument helper
)
from tests.conftest import (
    APPRAISALS,  # For the half-yearly code
    BASE,  # For the service's base URL
    DEBT,  # For the public-debt code
    DEFICIT,  # For the deficit code
    EURIBOR_1Y,  # For the one-year Euribor code
    EURIBOR_3M,  # For the three-month Euribor code
    GOODS,  # For the goods-trade code
    add_route,  # For registering a recorded answer
    half_years,  # For a half-yearly answer
    latest_half_year,  # For the latest half-year
    lista,  # For the exact ``listaSeries`` query
    load,  # For loading a recorded answer
    serve_half_years,  # For the service's answers for a half-yearly series
)

# --------------------------------------------------------------------------- #
# Construction and arguments
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize("lang", ["en", "ES", " es "])
def test_language_is_normalised(lang):
    """This function checks that ``lang`` is case-insensitive and stripped."""
    assert BdEClient(lang=lang, cache_dir=None).lang == lang.strip().lower()


def test_unknown_language_raises():
    """This function checks that only English and Spanish exist."""
    with pytest.raises(ValueError, match="lang must be one of en, es"):
        BdEClient(lang="fr")


def test_context_manager_closes_owned_session(monkeypatch):
    """This function checks that leaving the ``with`` block closes the session the client created."""
    closed: list[bool] = []
    client = BdEClient(cache_dir=None)
    monkeypatch.setattr(client._session, "close", lambda: closed.append(True))
    with client:
        pass
    assert closed == [True]


def test_borrowed_session_is_left_open(monkeypatch):
    """This function checks that a session passed in belongs to the caller and is not closed."""
    session = requests.Session()
    closed: list[bool] = []
    monkeypatch.setattr(session, "close", lambda: closed.append(True))
    with BdEClient(session=session, cache_dir=None):
        pass
    assert closed == []


def test_repr_shows_language_and_timeout():
    """This function checks that ``repr`` names the language and the timeout."""
    assert repr(BdEClient(lang="es", timeout=5)) == "BdEClient(lang='es', timeout=5)"


def test_throttle_is_shared_by_host_and_port():
    """This function checks that clients of one host share a budget; the port is part of the host."""
    assert BdEClient()._throttle_key() == "app.bde.es"
    local = BdEClient(base_url="http://localhost:8080/api/")
    assert local.base_url == "http://localhost:8080/api"
    assert local._throttle_key() == "localhost:8080"


@responses.activate
def test_user_agent_of_a_callers_session_is_kept():
    """This function checks that a caller's own User-Agent is kept; requests' stock one is replaced."""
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
    """This function checks that a dropped connection, once retries are spent, keeps its requests type."""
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
    """This function checks that codes are split on commas, stripped and de-duplicated in order."""
    assert _normalise_codes(codes) == expected


@pytest.mark.parametrize("codes", ["", " , ", []])
def test_no_codes_raises(codes):
    """This function checks that at least one code is required."""
    with pytest.raises(ValueError, match="at least one"):
        _normalise_codes(codes)


@pytest.mark.parametrize(
    ("rango", "expected"),
    [(None, None), ("max", "MAX"), ("30m", "30M"), (2024, "2024"), (" 36M ", "36M")],
)
def test_rango_is_normalised(rango, expected):
    """This function checks that period codes are upper-cased (the service is case-sensitive)."""
    assert _normalise_rango(rango) == expected


@pytest.mark.parametrize("rango", ["24M", "20245", "all", 99])
def test_bad_rango_raises(rango):
    """This function checks that unknown period codes fail before any request."""
    with pytest.raises(ValueError, match="rango must be"):
        _normalise_rango(rango)


def test_ranges_match_the_documentation():
    """This function checks the documented period codes."""
    assert RANGES == ("3M", "12M", "36M", "30M", "60M", "MAX")


# --------------------------------------------------------------------------- #
# Latest values (favoritas)
# --------------------------------------------------------------------------- #


@responses.activate
def test_get_latest(client):
    """This function checks that the latest values are parsed, in the requested order."""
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
    """This function checks that an unknown code (HTTP 200, ``errNum`` 404 entry) raises."""
    add_route("favoritas", "favoritas_missing")
    with pytest.raises(SeriesNotFoundError) as info:
        client.get_latest(f"{EURIBOR_1Y},NOPE_XYZ")
    assert info.value.codes == ("NOPE_XYZ",)
    assert "NOPE_XYZ" in str(info.value)


@responses.activate
def test_latest_frame(client):
    """This function checks the latest values as a frame, one row per series."""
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
    """This function checks that ``#`` goes out as ``%23``, ``%`` as ``%25`` and the comma as ``%2C``."""
    add_route("favoritas", "favoritas_en")
    client.get_latest(["A#1", "B%2"])

    url = str(responses.calls[0].request.url)
    assert "series=A%231%2CB%252" in url
    assert "idioma=en" in url


@responses.activate
def test_gzip_answers_are_decoded(client):
    """This function checks that the service answers with ``Content-Encoding: gzip``; it is decoded."""
    add_route("favoritas", "favoritas_en")
    latest = client.get_latest([EURIBOR_1Y, EURIBOR_3M])

    answer = responses.calls[0].response
    assert isinstance(answer, requests.Response)
    assert answer.headers["Content-Encoding"] == "gzip"
    assert latest[0].value == pytest.approx(1.334)


@responses.activate
def test_accents_survive_gzip(client):
    """This function checks that UTF-8 text such as Spanish accents decodes correctly."""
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
    """This function checks that the 412 answer naming an unknown code becomes SeriesNotFoundError."""
    add_route("listaSeries", "error_series_missing", status=412)
    with pytest.raises(SeriesNotFoundError) as info:
        client.get_metadata("NOPE_XYZ")
    assert info.value.codes == ("NOPE_XYZ",)


@responses.activate
def test_other_validation_errors_raise_http_error(client):
    """This function checks that other 412 answers carry the service's message."""
    add_route("listaSeries", "error_range", status=412)
    with pytest.raises(BdEHTTPError) as info:
        client.get_series_raw(EURIBOR_3M, rango="60M")
    assert info.value.status_code == 412
    assert info.value.detail == "El rango MAX no es correcto"
    assert "[412]" in str(info.value)


@responses.activate
def test_html_error_page_raises_http_error(client):
    """This function checks that a 400 HTML page is reported with a short slice of its text."""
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
    """This function checks that a JSON error body without messages still raises cleanly."""
    add_route("listaSeries", {"errNum": 500}, status=404)
    with pytest.raises(BdEHTTPError, match=r"\[404\]$"):
        client.get_metadata(EURIBOR_1Y)


@responses.activate
def test_non_json_success_raises(client):
    """This function checks that a 200 answer that is not JSON is a ValueError."""
    responses.get(f"{BASE}/favoritas", body="<html></html>", status=200)
    with pytest.raises(ValueError, match="not JSON"):
        client.get_latest(EURIBOR_1Y)


@responses.activate
def test_unexpected_shape_raises(client):
    """This function checks that a JSON object where a list is expected is a ValueError."""
    add_route("favoritas", {"serie": EURIBOR_1Y})
    with pytest.raises(ValueError, match="expected a list of objects"):
        client.get_latest(EURIBOR_1Y)


@responses.activate
def test_transient_errors_are_retried(client, sleeps):
    """This function checks that a 503 is retried, then the answer is used."""
    responses.get(f"{BASE}/favoritas", status=503)
    add_route("favoritas", "favoritas_en")

    assert len(client.get_latest([EURIBOR_1Y, EURIBOR_3M])) == 2
    assert len(responses.calls) == 2


# --------------------------------------------------------------------------- #
# Metadata
# --------------------------------------------------------------------------- #


@responses.activate
def test_get_metadata(client):
    """This function checks that metadata comes from one listaSeries request with the default range."""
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
    """This function checks that several codes come back in the order asked for."""
    add_route("listaSeries", "lista_debt_deficit_2024_en")
    infos = client.get_metadata([DEFICIT, DEBT])
    assert [i.code for i in infos] == [DEFICIT, DEBT]


# --------------------------------------------------------------------------- #
# Observations
# --------------------------------------------------------------------------- #


@responses.activate
def test_observations_tidy_shape(client):
    """This function checks a monthly series in the tidy shape, oldest first."""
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
    """This function checks that quarterly dates are the first day of the quarter."""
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
    """This function checks that several series stack, sorted by series code then date."""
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
    """This function checks that without a "Units" entry the symbol is the unit."""
    payload = load("lista_goods_2024_en")
    payload[0]["informacion"] = [
        i for i in payload[0]["informacion"] if i["titulo"] != "Units"
    ]
    add_route("listaSeries", payload)
    frame = client.get_observations(GOODS, rango="2024")
    assert set(frame["unit"]) == {"M€"}


@responses.activate
def test_daily_max_is_assembled_year_by_year(client):
    """This function checks that daily series refuse MAX: the client fetches one year per request."""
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
    """This function checks that non-daily series take one MAX request; daily ones are fetched by year."""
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
def test_codes_joined_by_commas_in_a_list(client):
    """This function checks a dotted and a daily code joined by a comma, the form of the API page."""
    joined = f"{GOODS},{EURIBOR_3M}"
    add_route("listaSeries", "error_range", params=lista(joined, "MAX"), status=412)
    monthly, daily = load("favoritas_en")
    latest = [monthly | {"serie": GOODS}, daily]
    add_route("favoritas", latest, params={"idioma": "en", "series": joined})
    add_route("listaSeries", "lista_goods_2024_en", params=lista(GOODS, "MAX"))
    add_route(
        "listaSeries", "lista_euribor3m_2026_en", params=lista(EURIBOR_3M, "2026")
    )

    frame = client.get_observations([joined], start="2026")
    # The made-up goods answer ends in 2024.
    assert frame["series_code"].unique().tolist() == [EURIBOR_3M]
    assert len(responses.calls) == 4


@responses.activate
def test_half_yearly_max_is_assembled_year_by_year(client):
    """This function checks that half-yearly series, for which the service refuses MAX, come in full by default."""
    serve_half_years()
    frame = client.get_observations(APPRAISALS)

    # MAX (refused), the latest values, then 2026, 2025 and 2024.
    assert len(responses.calls) == 5
    assert frame["value"].tolist() == [202412, 20256, 202512, 20266]
    assert frame["unit"].unique().tolist() == ["Units"]


@responses.activate
def test_half_years_are_dated_by_their_first_day(client):
    """This function checks that half-years share the rows of the first and the third quarter."""
    payload = [*load("lista_goods_2024_en"), half_years("2024-12", "2024-06")]
    add_route("listaSeries", payload)
    add_route("favoritas", [latest_half_year()])

    wide = client.get_observations([GOODS, APPRAISALS], rango="2024", wide=True)
    held = wide.loc[wide[APPRAISALS].notna(), "date"]
    assert held.dt.strftime("%Y-%m-%d").tolist() == ["2024-01-01", "2024-07-01"]
    assert len(wide) == 4
    latest = client.latest_frame(APPRAISALS)
    assert latest["date"].tolist() == [pd.Timestamp("2026-01-01")]


@responses.activate
def test_half_yearly_series_does_not_stop_the_others(client):
    """This function checks a monthly and a half-yearly series in one call, bounded by ``start``."""
    serve_half_years(EURIBOR_1Y, answer="lista_euribor_max_en", first=2025)
    frame = client.get_observations([EURIBOR_1Y, APPRAISALS], start="2025")

    counts = frame["series_code"].value_counts()
    assert counts[EURIBOR_1Y] == 23
    assert counts[APPRAISALS] == 3
    # 2024 is not asked for.
    assert len(responses.calls) == 5


@responses.activate
def test_metadata_of_a_half_yearly_series(client):
    """This function checks that a half-yearly series, which has no default range, is asked for by its latest year."""
    serve_half_years(EURIBOR_1Y, answer="lista_euribor_30m_en")
    monthly, half = client.get_metadata([EURIBOR_1Y, APPRAISALS])

    assert monthly.n_observations == 335
    assert half.frequency_name == "half-yearly"
    assert half.units == "Units"
    assert (half.first_date, half.last_date) == (
        dt.date(2024, 7, 1),
        dt.date(2026, 1, 1),
    )
    raw = client.get_series_raw([EURIBOR_1Y, APPRAISALS], rango=None)
    # The raw answer keeps the service's date.
    assert raw[1]["fechas"] == ["2026-06-01T09:15:00Z"]


@responses.activate
def test_get_series_raw_assembles_daily(client):
    """This function checks that the raw objects of a daily MAX hold every year, newest first."""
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
    """This function checks that only the refused-range answer triggers the daily fallback."""
    add_route("listaSeries", "error_series_missing", status=412)
    with pytest.raises(SeriesNotFoundError):
        client.get_observations("NOPE_XYZ")
    add_route("listaSeries", {"errNum": 500, "errMsgDebug": "rango"}, status=500)
    with pytest.raises(BdEHTTPError):
        BdEClient(cache_dir=None, requests_per_second=None).get_series_raw(EURIBOR_1Y)


@responses.activate
def test_get_series_raw_passes_the_range(client):
    """This function checks that a period code goes to the service unchanged (upper-cased)."""
    add_route("listaSeries", "lista_euribor_30m_en", params=lista(EURIBOR_1Y, "30M"))
    raw = client.get_series_raw(EURIBOR_1Y, rango="30m")
    assert len(raw[0]["fechas"]) == 31


@responses.activate
def test_default_range(client):
    """This function checks that ``rango=None`` leaves the parameter out."""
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
    """This function checks that a period bound covers the whole period; a full date is inclusive."""
    add_route("listaSeries", "lista_euribor_30m_en")
    frame = client.get_observations(EURIBOR_1Y, rango="30M", start=start, end=end)

    assert len(frame) == rows
    assert frame["date"].min() == pd.Timestamp(first)
    assert frame["date"].max() == pd.Timestamp(last)


def test_bad_bound_raises(client):
    """This function checks that a bound that is not a date fails before any request."""
    with pytest.raises(ValueError, match="Cannot parse"):
        client.get_observations(EURIBOR_1Y, start="soon")


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ("01/11/2026", "two readings"),
        ("1-9-2025", "two readings"),
        ("01.11.2026", "two readings"),
        ("01/11/2026 00:00", "two readings"),
        ("01/11/26", "four-digit year"),
        ("26-11-01", "four-digit year"),
        ("Nov 26", "four-digit year"),
        ("1/11", "four-digit year"),
        ("011126", "four-digit year"),
        ("2026,10", "comma"),
        ("2025,2026", "comma"),
        (2026.10, "decimal number"),
        ("25/13/2026", "Cannot parse"),
    ],
)
@pytest.mark.parametrize("bound", ["start", "end"])
def test_dates_that_can_be_misread_are_refused(client, bound, bad, message):
    """This function checks that a date with two readings, or without a year, is refused before a request."""
    with pytest.raises(ValueError, match=message) as error:
        client.get_observations(EURIBOR_1Y, **{bound: bad})
    if message != "Cannot parse":
        assert "2026-11-01" in str(error.value)


@responses.activate
@pytest.mark.parametrize(
    "bound",
    [
        "2026-10-15",
        "20261015",
        "2026/10/15",
        "15/10/2026",
        "10/15/2026",
        "15.10.2026",
        "15 Oct 2026",
        dt.date(2026, 10, 15),
        pd.Timestamp("2026-10-15"),
    ],
)
def test_dates_with_one_reading(client, bound):
    """This function checks the spellings of a day that leave no doubt, as a start and as an end."""
    add_route("listaSeries", "lista_euribor_max_en")
    after = client.get_observations(EURIBOR_1Y, start=bound)
    assert after["date"].tolist() == [pd.Timestamp("2026-11-01")]
    until = client.get_observations(EURIBOR_1Y, end=bound)
    assert until["date"].max() == pd.Timestamp("2026-10-01")


@responses.activate
@pytest.mark.parametrize(
    "bound", ["2026-10", "202610", "2026.10", "10/2026", "Oct 2026", "2026-M10"]
)
def test_months_with_one_reading(client, bound):
    """This function checks the spellings of a month, which a bound covers as a whole."""
    add_route("listaSeries", "lista_euribor_max_en")
    frame = client.get_observations(EURIBOR_1Y, start=bound, end=bound)
    assert frame["date"].tolist() == [pd.Timestamp("2026-10-01")]


@responses.activate
@pytest.mark.parametrize(
    ("start", "end", "rows"),
    [
        ("2025-03-01", "2025-03-01", 1),
        ("2025-03", "2025-03", 1),
        ("2025-03", "2025", 10),
        ("2025-12-31", "2025", 0),
    ],
)
def test_start_inside_the_end_period(client, start, end, rows):
    """This function checks that ``start`` is compared with the last day that ``end`` covers."""
    add_route("listaSeries", "lista_euribor_max_en")
    assert len(client.get_observations(EURIBOR_1Y, start=start, end=end)) == rows


@pytest.mark.parametrize(
    ("start", "end"),
    [("2026-05", "2026-01"), ("2026", "2025"), ("2025-03-02", "2025-03-01")],
)
def test_start_after_end_is_refused(client, start, end):
    """This function checks that exchanged bounds raise, without a request."""
    with pytest.raises(ValueError, match=rf"start \({start}\) is after end \({end}\)"):
        client.get_observations(EURIBOR_1Y, start=start, end=end)


@responses.activate
def test_wide(client):
    """This function checks that ``wide=True`` gives one column per series code."""
    add_route("listaSeries", "lista_debt_deficit_2024_en")
    frame = client.get_observations([DEBT, DEFICIT], rango="2024", wide=True)

    assert frame.columns.tolist() == ["date", DEBT, DEFICIT]
    assert len(frame) == 4
    assert frame.loc[frame["date"] == "2024-10-01", DEBT].item() == pytest.approx(61.9)


@responses.activate
def test_wide_empty(client):
    """This function checks that an empty result pivots to a bare date column."""
    add_route("listaSeries", "lista_euribor_30m_en")
    frame = client.get_observations(EURIBOR_1Y, rango="30M", start="2030", wide=True)
    assert frame.columns.tolist() == ["date"]
    assert frame.empty


@responses.activate
def test_as_polars(client):
    """This function checks that ``as_polars=True`` returns a polars frame."""
    add_route("listaSeries", "lista_goods_2024_en")
    frame = client.get_observations(GOODS, rango="2024", as_polars=True)
    assert isinstance(frame, pl.DataFrame)
    assert frame.columns == ["date", "series_code", "description", "value", "unit"]
    assert frame.height == 4


@responses.activate
def test_series_without_observations(client):
    """This function checks that a series with no dates gives an empty tidy frame."""
    payload = load("lista_goods_2024_en")
    payload[0]["fechas"], payload[0]["valores"] = [], []
    add_route("listaSeries", payload)
    frame = client.get_observations(GOODS, rango="2024")

    assert frame.empty
    assert frame.columns.tolist() == ["date", *TIDY_DIMS, "value", "unit"]


@responses.activate
def test_mismatched_dates_and_values_raise(client):
    """This function checks that a malformed answer (dates and values differ in length) is an error."""
    payload = load("lista_goods_2024_en")
    payload[0]["valores"] = payload[0]["valores"][:2]
    add_route("listaSeries", payload)
    with pytest.raises(ValueError, match="4 dates but 2 values"):
        client.get_observations(GOODS, rango="2024")


@responses.activate
def test_bad_date_raises(client):
    """This function checks that a date that is not ISO is reported."""
    payload = load("lista_goods_2024_en")
    payload[0]["fechas"][0] = "Q4 2024"
    add_route("listaSeries", payload)
    with pytest.raises(ValueError, match="Unexpected date"):
        client.get_observations(GOODS, rango="2024")
