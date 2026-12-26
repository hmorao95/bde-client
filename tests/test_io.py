"""This module tests the file writers and the incremental helpers."""

from __future__ import annotations  # For postponed evaluation of annotations

import openpyxl  # For opening the written workbook
import pandas as pd  # For reading the written files
import pytest  # For approximations and raised errors
import responses  # For mocking the service
from wrapkit.incremental import SchemaChangeError  # For the column-change error

from tests.conftest import (
    APPRAISALS,  # For the half-yearly code
    EURIBOR_1Y,  # For the one-year Euribor code
    GOODS,  # For the goods-trade code
    add_route,  # For registering a recorded answer
    load,  # For loading a recorded answer
    serve_half_years,  # For the service's answers for a half-yearly series
)

# --------------------------------------------------------------------------- #
# Writers
# --------------------------------------------------------------------------- #


@responses.activate
def test_to_csv(client, tmp_path):
    """This function checks that ``to_csv`` writes the tidy shape without an index."""
    add_route("listaSeries", "lista_goods_2024_en")
    path = tmp_path / "goods.csv"

    assert client.to_csv(path, GOODS, rango="2024") == 4
    frame = pd.read_csv(path)
    assert frame.columns.tolist() == [
        "date",
        "series_code",
        "description",
        "value",
        "unit",
    ]
    assert frame["date"].tolist()[0] == "2024-01-01"


@responses.activate
def test_to_csv_wide(client, tmp_path):
    """This function checks that ``wide=True`` writes one column per code."""
    add_route("listaSeries", "lista_goods_2024_en")
    path = tmp_path / "goods.csv"
    client.to_csv(path, GOODS, rango="2024", wide=True)
    assert pd.read_csv(path).columns.tolist() == ["date", GOODS]


@responses.activate
def test_to_excel(client, tmp_path):
    """This function checks that ``to_excel`` writes a ``data`` sheet."""
    add_route("listaSeries", "lista_goods_2024_en")
    path = tmp_path / "goods.xlsx"

    assert client.to_excel(path, GOODS, rango="2024") == 4
    book = openpyxl.load_workbook(path)
    assert book.sheetnames == ["data"]
    assert book["data"]["B1"].value == "series_code"


@responses.activate
def test_to_parquet(client, tmp_path):
    """This function checks that ``to_parquet`` round-trips the tidy shape."""
    add_route("listaSeries", "lista_goods_2024_en")
    path = client.to_parquet(tmp_path / "goods.parquet", GOODS, rango="2024")

    frame = pd.read_parquet(path)
    assert len(frame) == 4
    assert frame["value"].sum() == pytest.approx(-2980.0)


# --------------------------------------------------------------------------- #
# Incremental updates
# --------------------------------------------------------------------------- #


def _serve_max(payload=None):
    """This function serves the monthly MAX answer (or a variant) for every listaSeries call."""
    add_route("listaSeries", payload or "lista_euribor_max_en")


def _drop_latest(months: int):
    """This function returns the MAX answer without its newest ``months`` observations."""
    payload = load("lista_euribor_max_en")
    payload[0]["fechas"] = payload[0]["fechas"][months:]
    payload[0]["valores"] = payload[0]["valores"][months:]
    return payload


@responses.activate
def test_update_csv_first_run_writes_everything(client, tmp_path):
    """This function checks that without a file, the full history is written."""
    _serve_max()
    path = tmp_path / "rates.csv"

    changed = client.update_csv(path, EURIBOR_1Y)

    assert len(changed) == 335
    assert len(pd.read_csv(path)) == 335


@responses.activate
def test_update_csv_refuses_other_columns(client, tmp_path):
    """This function checks that a stored file with other columns raises and is left as it is."""
    _serve_max()
    path = tmp_path / "rates.csv"
    client.update_csv(path, EURIBOR_1Y)
    stored = pd.read_csv(path)
    stored["note"] = "x"
    stored.to_csv(path, index=False)
    written = path.read_bytes()

    with pytest.raises(SchemaChangeError, match="note"):
        client.update_csv(path)
    assert path.read_bytes() == written


def test_update_csv_needs_codes_first_time(client, tmp_path):
    """This function checks that the first run cannot infer which series to fetch."""
    with pytest.raises(ValueError, match="Provide series codes"):
        client.update_csv(tmp_path / "rates.csv")


def test_update_csv_rejects_negative_lookback(client, tmp_path):
    """This function checks that ``lookback_days`` must not be negative."""
    with pytest.raises(ValueError, match="lookback_days"):
        client.update_csv(tmp_path / "rates.csv", EURIBOR_1Y, lookback_days=-1)


@responses.activate
def test_update_csv_appends_new_months(client, tmp_path):
    """This function checks that a later run adds only the new months and leaves the rest."""
    path = tmp_path / "rates.csv"
    _serve_max(_drop_latest(2))
    client.update_csv(path, EURIBOR_1Y)
    responses.reset()
    _serve_max()

    changed = client.update_csv(path)

    assert changed["date"].dt.strftime("%Y-%m").tolist() == ["2026-10", "2026-11"]
    stored = pd.read_csv(path)
    assert len(stored) == 335
    assert stored["date"].is_monotonic_increasing


@responses.activate
def test_update_csv_picks_up_revisions(client, tmp_path):
    """This function checks that a revised value inside the look-back window overwrites the stored one."""
    path = tmp_path / "rates.csv"
    _serve_max()
    client.update_csv(path, EURIBOR_1Y)
    responses.reset()
    revised = load("lista_euribor_max_en")
    revised[0]["valores"][1] = 9.999  # 2026-10
    _serve_max(revised)

    changed = client.update_csv(path)

    assert len(changed) == 1
    stored = pd.read_csv(path)
    assert stored.loc[stored["date"] == "2026-10-01", "value"].item() == pytest.approx(
        9.999
    )


@responses.activate
def test_update_csv_ignores_revisions_outside_the_window(client, tmp_path):
    """This function checks that with ``lookback_days=0`` an older revised value is left alone."""
    path = tmp_path / "rates.csv"
    _serve_max()
    client.update_csv(path, EURIBOR_1Y)
    responses.reset()
    revised = load("lista_euribor_max_en")
    revised[0]["valores"][5] = 9.999
    _serve_max(revised)

    assert client.update_csv(path, lookback_days=0).empty


@responses.activate
def test_update_csv_no_change_leaves_file(client, tmp_path):
    """This function checks that when nothing is new or revised, the file is not rewritten."""
    path = tmp_path / "rates.csv"
    _serve_max()
    client.update_csv(path, EURIBOR_1Y)
    before = path.stat().st_mtime_ns

    assert client.update_csv(path).empty
    assert path.stat().st_mtime_ns == before


@responses.activate
def test_update_csv_adds_a_new_series_in_full(client, tmp_path):
    """This function checks that a code not yet in the file is added with its whole history."""
    path = tmp_path / "rates.csv"
    _serve_max()
    client.update_csv(path, EURIBOR_1Y)
    responses.reset()
    add_route("listaSeries", "lista_goods_2024_en")

    # Only the new code is fetched (the goods answer stands in for its MAX).
    changed = client.update_csv(path, [GOODS])

    assert set(changed["series_code"]) == {GOODS}
    assert set(pd.read_csv(path)["series_code"]) == {EURIBOR_1Y, GOODS}


@responses.activate
def test_update_csv_on_empty_file(client, tmp_path):
    """This function checks that a zero-byte file counts as no stored data."""
    path = tmp_path / "rates.csv"
    path.write_text("")
    _serve_max()

    assert len(client.update_csv(path, EURIBOR_1Y)) == 335


@responses.activate
def test_update_csv_with_a_half_yearly_series(client, tmp_path):
    """This function checks that a half-yearly series is written with the monthly one, and continued."""
    path = tmp_path / "rates.csv"
    serve_half_years(EURIBOR_1Y, answer=_drop_latest(2))
    assert len(client.update_csv(path, [EURIBOR_1Y, APPRAISALS])) == 333 + 4
    stored = pd.read_csv(path)
    assert stored.loc[stored["series_code"] == APPRAISALS, "date"].tolist() == [
        "2024-07-01",
        "2025-01-01",
        "2025-07-01",
        "2026-01-01",
    ]
    responses.reset()
    serve_half_years(EURIBOR_1Y, answer="lista_euribor_max_en")

    # The file lists the half-yearly series last, as serve_half_years does.
    assert len(client.update_csv(path)) == 2
    assert client.update_csv(path).empty


@responses.activate
def test_old_half_year_dates_are_refused(client, tmp_path):
    """This function checks that a file with half-years dated June and December is not continued beside them."""
    serve_half_years()
    path = tmp_path / "appraisals.csv"
    path.write_text(
        "date,series_code,description,value,unit\n"
        f"2025-06-01,{APPRAISALS},Appraisals,20256.0,Units\n"
        f"2025-12-01,{APPRAISALS},Appraisals,202512.0,Units\n",
        encoding="utf-8",
    )
    written = path.read_bytes()

    for refresh in (client.update_csv, client.new_observations):
        with pytest.raises(ValueError, match=f"{APPRAISALS} date half-years 1 June"):
            refresh(path)
    assert path.read_bytes() == written

    # The way out that the message names: five months off the stored dates.
    stored = pd.read_csv(path, parse_dates=["date"])
    stored["date"] -= pd.DateOffset(months=5)
    stored.to_csv(path, index=False)
    changed = client.update_csv(path, lookback_days=0)
    assert changed["date"].tolist() == [pd.Timestamp("2026-01-01")]
    assert pd.read_csv(path)["value"].tolist() == [20256, 202512, 20266]


def test_existing_needs_tidy_columns(client, tmp_path):
    """This function checks that a CSV that is not in the tidy shape is rejected."""
    path = tmp_path / "other.csv"
    path.write_text("a,b\n1,2\n")
    with pytest.raises(ValueError, match="missing required column"):
        client.new_observations(path)


@responses.activate
def test_new_observations_from_frame(client):
    """This function checks that only rows after each series' last stored date are returned."""
    _serve_max(_drop_latest(3))
    have = client.get_observations(EURIBOR_1Y)
    responses.reset()
    _serve_max()

    missing = client.new_observations(have)

    assert missing["date"].dt.strftime("%Y-%m").tolist() == [
        "2026-09",
        "2026-10",
        "2026-11",
    ]


@responses.activate
def test_new_observations_first_run(client):
    """This function checks that with nothing stored, everything is new."""
    _serve_max()
    assert len(client.new_observations(None, EURIBOR_1Y)) == 335
