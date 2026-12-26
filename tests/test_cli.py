"""This module tests the ``bde`` command line (python-fire), driven through ``main``."""

from __future__ import annotations  # For postponed evaluation of annotations

import inspect  # For listing the options of the commands
import io  # For reading the printed CSV
import logging  # For the package logger's handlers

import pandas as pd  # For reading the printed and written CSV
import pytest  # For parameters and raised errors
import responses  # For mocking the service
from fire import decorators  # For the parsers registered on the commands

from bde.cli import (
    BdECLI,  # For listing the commands
    _codes,  # For splitting the codes
    _lookback_days,  # For validating the look-back flag
    cli,  # For the console-script entry point
    main,  # For running the commands
)
from tests.conftest import (
    DEBT,  # For the public-debt code
    DEFICIT,  # For the deficit code
    EURIBOR_1Y,  # For the one-year Euribor code
    EURIBOR_3M,  # For the three-month Euribor code
    GOODS,  # For the goods-trade code
    add_route,  # For registering a recorded answer
    lista,  # For the exact ``listaSeries`` query
)


def test_codes_are_flattened():
    """This function checks that tuples and lists of codes are unpacked."""
    assert _codes(("A", ("B", "C"), ["D"])) == ["A", "B", "C", "D"]


@pytest.mark.parametrize(
    "typed",
    [
        ("A#1", "B.C$%_Z"),
        ("A#1,B.C$%_Z",),
        ("A#1, B.C$%_Z",),
        ("[A#1,B.C$%_Z]",),
        ("('A#1', 'B.C$%_Z')",),
        ('"A#1"', "'B.C$%_Z'"),
    ],
)
def test_codes_as_typed(typed):
    """This function checks the forms in which two codes can be typed, with every sign the BdE uses."""
    assert _codes(typed) == ["A#1", "B.C$%_Z"]


def test_every_option_has_a_parser():
    """This function checks that no option falls back on the parser of the codes, which keeps text."""
    with pytest.raises(SystemExit):
        main(["latest"])
    for name, command in vars(BdECLI).items():
        if name.startswith("_"):
            continue
        parsers = decorators.GetParseFns(command)
        options = {
            p.name
            for p in inspect.signature(command).parameters.values()
            if p.name != "self" and p.kind is not p.VAR_POSITIONAL
        }
        assert options <= set(parsers["named"]), name
        assert parsers["default"] is str


@pytest.mark.parametrize("bad", ["7", 7.5, True])
def test_lookback_days_must_be_whole(bad):
    """This function checks that only a whole number of days is accepted."""
    with pytest.raises(ValueError, match="lookback-days"):
        _lookback_days(bad)


@responses.activate
def test_latest(capsys):
    """This function checks that ``bde latest`` prints CSV and returns it."""
    add_route(
        "favoritas",
        "favoritas_en",
        params={"idioma": "en", "series": f"{EURIBOR_1Y},{EURIBOR_3M}"},
    )
    out = main(["--no-cache", "latest", EURIBOR_1Y, EURIBOR_3M])

    frame = pd.read_csv(io.StringIO(out))
    assert frame["series_code"].tolist() == [EURIBOR_1Y, EURIBOR_3M]
    assert frame["date"].tolist() == ["2026-11-01", "2026-12-10"]
    assert EURIBOR_1Y in capsys.readouterr().out


@responses.activate
def test_printed_csv_has_one_line_end_per_row(tmp_path, capsys):
    """This function checks that redirected output has no empty lines, on Windows either."""
    add_route("listaSeries", "lista_euribor_max_en")
    add_route("favoritas", "favoritas_en")
    missing = str(tmp_path / "missing.csv")
    for command in (
        ["latest", EURIBOR_1Y, EURIBOR_3M],
        ["observations", EURIBOR_1Y],
        ["new-observations", missing, EURIBOR_1Y],
    ):
        main(command)
        printed = capsys.readouterr().out
        assert "\r" not in printed
        assert printed.endswith("\n")
        assert "" not in printed.removesuffix("\n").split("\n")


@responses.activate
def test_comma_separated_codes():
    """This function checks that ``A,B`` (one Fire tuple) asks for both codes."""
    add_route(
        "favoritas",
        "favoritas_en",
        params={"idioma": "en", "series": f"{EURIBOR_1Y},{EURIBOR_3M}"},
    )
    out = main(["--no-cache", "latest", f"{EURIBOR_1Y},{EURIBOR_3M}"])
    assert len(pd.read_csv(io.StringIO(out))) == 2


@responses.activate
def test_code_with_a_hash():
    """This function checks that a ``#``, which starts a comment for Fire, stays in the code."""
    code = "DM_Z#ES0000A95"
    entry = {
        "serie": code,
        "codFrecuencia": "M",
        "fechaValor": "2026-11-01T09:15:00Z",
        "valor": 1.5,
    }
    add_route("favoritas", [entry], params={"idioma": "en", "series": code})
    out = main(["latest", code])

    assert pd.read_csv(io.StringIO(out))["series_code"].tolist() == [code]


@responses.activate
def test_file_name_with_a_hash(tmp_path, monkeypatch):
    """This function checks that a ``#`` in a file name does not end it."""
    add_route("listaSeries", "lista_euribor_max_en")
    monkeypatch.chdir(tmp_path)

    assert main(["to-csv", "rates#1.csv", EURIBOR_1Y]) == (
        "Wrote 335 rows to rates#1.csv"
    )
    assert main(["update-csv", "rates#1.csv", "--lookback-days", "30"]).startswith(
        "Added or revised 0"
    )
    assert len(pd.read_csv("rates#1.csv")) == 335


@responses.activate
def test_month_written_with_a_point():
    """This function checks that ``2026.10`` is October, not the number 2026.1."""
    add_route("listaSeries", "lista_euribor_max_en")
    out = main(["observations", EURIBOR_1Y, "--start", "2026.10", "--end", "None"])

    assert pd.read_csv(io.StringIO(out))["date"].tolist() == [
        "2026-10-01",
        "2026-11-01",
    ]


@responses.activate
def test_blank_code_does_not_mean_every_series(tmp_path, capsys):
    """This function checks that an empty code is refused instead of refreshing the whole file."""
    add_route("listaSeries", "lista_euribor_max_en")
    path = str(tmp_path / "rates.csv")
    main(["update-csv", path, EURIBOR_1Y])

    with pytest.raises(SystemExit):
        main(["update-csv", path, ""])
    assert "at least one" in capsys.readouterr().err
    assert len(responses.calls) == 1


@responses.activate
def test_spanish():
    """This function checks that ``--lang es`` asks for Spanish text."""
    add_route(
        "listaSeries", "lista_euribor_30m_es", params=lista(EURIBOR_1Y, idioma="es")
    )
    out = main(["--lang", "es", "--no-cache", "metadata", EURIBOR_1Y])
    assert out[EURIBOR_1Y].startswith(
        "Euribor a un año (monthly; Porcentaje; 335 observations"
    )


@responses.activate
def test_metadata_dotted_code():
    """This function checks that a code with dots stays one string."""
    add_route("listaSeries", "lista_goods_2024_en", params=lista(GOODS))
    out = main(["--no-cache", "metadata", GOODS])
    assert out == {
        GOODS: "BP. Goods. Balance (quarterly; Millions of euros; 134 observations, 1993-01-01 to 2026-04-01)"
    }


@responses.activate
def test_observations_with_year_range():
    """This function checks that ``--rango 2024`` (an int to Fire) goes out as text."""
    add_route(
        "listaSeries",
        "lista_debt_deficit_2024_en",
        params=lista(f"{DEBT},{DEFICIT}", "2024"),
    )
    out = main(
        ["--no-cache", "observations", DEBT, DEFICIT, "--rango", "2024", "--wide"]
    )

    frame = pd.read_csv(io.StringIO(out))
    assert frame.columns.tolist() == ["date", DEBT, DEFICIT]
    assert frame["date"].tolist()[0] == "2024-01-01"


@responses.activate
def test_observations_bare_flag_before_codes():
    """This function checks that a bare ``--wide`` before the codes does not swallow one."""
    add_route("listaSeries", "lista_goods_2024_en")
    out = main(
        [
            "--no-cache",
            "observations",
            "--wide",
            GOODS,
            "--rango",
            "2024",
            "--start",
            "2024",
            "--end",
            "2024-Q2",
        ]
    )
    assert len(pd.read_csv(io.StringIO(out))) == 2


@responses.activate
def test_writers(tmp_path):
    """This function checks that ``to-csv``, ``to-excel`` and ``to-parquet`` write files and report."""
    add_route("listaSeries", "lista_goods_2024_en")
    csv, xlsx, parquet = (
        tmp_path / f"goods.{ext}" for ext in ("csv", "xlsx", "parquet")
    )

    assert (
        main(["--no-cache", "to-csv", str(csv), GOODS, "--rango", "2024"])
        == f"Wrote 4 rows to {csv}"
    )
    assert (
        main(["--no-cache", "to-excel", str(xlsx), GOODS, "--rango", "2024"])
        == f"Wrote 4 rows to {xlsx}"
    )
    assert (
        main(["--no-cache", "to-parquet", str(parquet), GOODS, "--rango", "2024"])
        == f"Wrote {parquet}"
    )
    assert csv.is_file()
    assert xlsx.is_file()
    assert parquet.is_file()


@responses.activate
def test_update_csv_and_new_observations(tmp_path):
    """This function checks ``update-csv`` then ``new-observations`` on the same file."""
    add_route("listaSeries", "lista_euribor_max_en")
    path = tmp_path / "rates.csv"

    assert (
        main(["--no-cache", "update-csv", str(path), EURIBOR_1Y])
        == f"Added or revised 335 observations in {path}"
    )
    assert (
        main(["--no-cache", "update-csv", str(path), "--lookback-days", "0"])
        == f"Added or revised 0 observations in {path}"
    )
    out = main(["--no-cache", "new-observations", str(path)])
    assert out.strip() == "date,series_code,description,value,unit"


@responses.activate
def test_cache_dir_flag(tmp_path):
    """This function checks that ``--cache-dir`` stores answers there; a repeat call is not sent."""
    add_route("favoritas", "favoritas_en")
    cache = tmp_path / "cache"
    main(["--cache-dir", str(cache), "latest", EURIBOR_1Y, EURIBOR_3M])
    main(["--cache-dir", str(cache), "latest", EURIBOR_1Y, EURIBOR_3M])

    assert len(responses.calls) == 1
    assert list(cache.glob("*.json"))


@responses.activate
def test_no_cache_by_default(tmp_path):
    """This function checks that without ``--cache-dir``, every command asks the service."""
    add_route("favoritas", "favoritas_en")
    main(["latest", EURIBOR_1Y, EURIBOR_3M])
    main(["latest", EURIBOR_1Y, EURIBOR_3M])
    assert len(responses.calls) == 2


@responses.activate
def test_no_cache_wins_over_cache_dir(tmp_path):
    """This function checks that ``--no-cache`` turns off a ``--cache-dir`` given with it."""
    add_route("favoritas", "favoritas_en")
    cache = tmp_path / "cache"
    for _ in range(2):
        main(["--cache-dir", str(cache), "--no-cache", "latest", EURIBOR_1Y])
    assert len(responses.calls) == 2
    assert not cache.exists()


@responses.activate
def test_unknown_code_is_a_clean_error(capsys):
    """This function checks that an unknown code prints one ``Error:`` line and exits 1."""
    add_route("listaSeries", "error_series_missing", status=412)
    with pytest.raises(SystemExit) as info:
        main(["--no-cache", "observations", "NOPE_XYZ"])

    assert info.value.code == 1
    err = capsys.readouterr().err
    assert err.strip() == "Error: Unknown BdE series code(s): NOPE_XYZ"


def test_bad_language_is_a_clean_error(capsys):
    """This function checks that an unknown language is reported, not a traceback."""
    with pytest.raises(SystemExit):
        main(["--lang", "fr", "latest", EURIBOR_1Y])
    assert "lang must be one of en, es" in capsys.readouterr().err


def test_bad_log_level_is_a_clean_error(capsys):
    """This function checks that an unknown log level is reported."""
    with pytest.raises(SystemExit):
        main(["--log-level", "loud", "latest", EURIBOR_1Y])
    assert "log_level must be one of" in capsys.readouterr().err


@responses.activate
def test_log_file_gets_debug_lines(tmp_path):
    """This function checks that ``--log-file`` keeps a full DEBUG log, including the request."""
    add_route("favoritas", "favoritas_en")
    log_file = tmp_path / "bde.log"
    main(["--no-cache", "--log-file", str(log_file), "latest", EURIBOR_1Y, EURIBOR_3M])
    for handler in logging.getLogger("bde").handlers:
        handler.flush()

    text = log_file.read_text("utf-8")
    assert "GET favoritas" in text
    assert "HTTP 200 for favoritas" in text


@responses.activate
def test_console_entry_point_returns_none(monkeypatch, capsys):
    """This function checks that ``cli()`` prints once and returns ``None``, so the script exits 0."""
    add_route("favoritas", "favoritas_en")
    monkeypatch.setattr(
        "sys.argv", ["bde", "--no-cache", "latest", EURIBOR_1Y, EURIBOR_3M]
    )

    assert cli() is None
    captured = capsys.readouterr()
    assert captured.out.count(EURIBOR_1Y) == 1
    assert not captured.err
