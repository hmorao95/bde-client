"""Shared pytest fixtures for the bde test-suite.

The JSON files in ``tests/fixtures`` have the shape of the BdE web service's
answers (series codes, labels and dates as recorded on 2026-12-11), but every
value, statistic and source text is made up (see ``tests/fixtures/NOTICE.md``).
The mocked routes serve them gzip-encoded, as the service does.
"""

from __future__ import annotations

import copy
import gzip
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
import responses
from responses import matchers
from wrapkit.testing import cli_logger_fixture

from bde import BdEClient
from bde.cli import _CLI_HANDLER_FLAG

if TYPE_CHECKING:
    from collections.abc import Iterator

# wrapkit's fixtures: fresh throttles, recorded sleeps, a fake home.
pytest_plugins = ["wrapkit.testing"]

# Root URL every mocked ``responses`` route is registered against.
BASE = "https://app.bde.es/bierest/resources/srdatosapp"

# Where the recorded answers live.
FIXTURES = Path(__file__).parent / "fixtures"

# Series codes used across the tests.
EURIBOR_1Y = "D_1NBAF472"
EURIBOR_3M = "D_DNBAD172"
GOODS = "DEEQ.N.ES.W1.S1.S1.T.B.G._Z._Z._Z.EUR._T._X.N.ALL"
DEBT = "DTNPDE2010_P0000P_PS_APU"
DEFICIT = "DTNSEC2010_S0000P_APU_SUMAMOVIL"

_CACHE: dict[str, Any] = {}


def load(name: str) -> Any:
    """Return a fresh copy of a recorded answer.

    Args:
        name: The fixture's file name without ``.json``.

    Returns:
        The decoded JSON.
    """
    if name not in _CACHE:
        _CACHE[name] = json.loads((FIXTURES / f"{name}.json").read_text("utf-8"))
    return copy.deepcopy(_CACHE[name])


def add_route(
    endpoint: str,
    payload: Any,
    *,
    params: dict[str, str] | None = None,
    status: int = 200,
) -> None:
    """Register a gzip-encoded JSON answer, as the real service sends it.

    Args:
        endpoint: ``favoritas`` or ``listaSeries``.
        payload: The JSON to serve (or a fixture name as ``str``).
        params: When given, the route only matches exactly this query.
        status: The HTTP status.
    """
    data = load(payload) if isinstance(payload, str) else payload
    body = gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8"))
    match = [matchers.query_param_matcher(params)] if params is not None else []
    responses.add(
        responses.GET,
        f"{BASE}/{endpoint}",
        body=body,
        status=status,
        headers={"Content-Encoding": "gzip"},
        content_type="application/json;charset=UTF-8",
        match=match,
    )


def lista(series: str, rango: str | None = None, idioma: str = "en") -> dict[str, str]:
    """Return the exact query of a ``listaSeries`` request.

    Args:
        series: The comma-joined codes.
        rango: The range, if any.
        idioma: The language.

    Returns:
        The query parameters.
    """
    query = {"idioma": idioma, "series": series}
    if rango is not None:
        query["rango"] = rango
    return query


@pytest.fixture
def client() -> Iterator[BdEClient]:
    """Return a client without an on-disk cache."""
    with BdEClient(cache_dir=None) as instance:
        yield instance


@pytest.fixture(autouse=True)
def _home(isolated_home: Path) -> None:
    """Point the home directory at a temporary folder.

    ``DEFAULT_CACHE_DIR`` means ``~/.cache/bde``; a test that opts in to it
    must not touch the real home directory.
    """


# Undo any CLI logging setup a test made, so tests stay independent.
_reset_package_logger = cli_logger_fixture("bde", _CLI_HANDLER_FLAG)


@pytest.fixture(autouse=True)
def sleeps(wrapkit_fresh_throttles: None, wrapkit_sleeps: list[float]) -> list[float]:
    """Record wrapkit's throttle and retry sleeps instead of sleeping.

    The throttle's request history is shared per host across clients, so it
    is also cleared, letting each test start with a fresh budget. The clock
    moves only by the recorded sleeps.

    Returns:
        The seconds each sleep asked for, in order.
    """
    return wrapkit_sleeps
