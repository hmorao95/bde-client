"""This module tests the on-disk cache and the request limit."""

from __future__ import annotations  # For postponed evaluation of annotations

from pathlib import Path  # For the home cache folder

import pytest  # For parameters and raised errors
import responses  # For mocking the service
from wrapkit.cache import DEFAULT_CACHE_DIR  # For opting in to the default cache
from wrapkit.http import RateLimitError  # For the rate-limit error

from bde import BdEClient  # For the client under test
from bde.cli import main  # For the CLI entry point
from bde.client import (
    DEFAULT_CACHE_TTL,  # For the default cache lifetime
    RATE_LIMIT,  # For the request rate limit
)
from tests.conftest import (
    BASE,  # For the service's base URL
    EURIBOR_1Y,  # For the one-year Euribor code
    EURIBOR_3M,  # For the three-month Euribor code
    add_route,  # For registering a recorded answer
)

# --------------------------------------------------------------------------- #
# Cache
# --------------------------------------------------------------------------- #


@responses.activate
def test_cache_serves_repeat_requests(tmp_path, sleeps):
    """This function checks that a repeated request is answered from disk, without waiting or a call."""
    add_route("favoritas", "favoritas_en")
    client = BdEClient(cache_dir=tmp_path / "cache")

    first = client.get_latest([EURIBOR_1Y, EURIBOR_3M])
    second = client.get_latest([EURIBOR_1Y, EURIBOR_3M])

    assert first == second
    assert len(responses.calls) == 1
    assert sleeps == []
    assert len(list((tmp_path / "cache").glob("*.json"))) == 1


@responses.activate
def test_no_cache_by_default(tmp_path):
    """This function checks that by default nothing is cached: every call asks the service."""
    add_route("favoritas", "favoritas_en")
    client = BdEClient()
    client.get_latest([EURIBOR_1Y, EURIBOR_3M])
    client.get_latest([EURIBOR_1Y, EURIBOR_3M])
    assert len(responses.calls) == 2
    assert not (Path.home() / ".cache" / "bde").exists()


@responses.activate
def test_default_cache_dir_is_under_home(tmp_path):
    """This function checks that ``DEFAULT_CACHE_DIR`` opts in to ``~/.cache/bde``."""
    add_route("favoritas", "favoritas_en")
    BdEClient(cache_dir=DEFAULT_CACHE_DIR).get_latest([EURIBOR_1Y, EURIBOR_3M])

    assert list((Path.home() / ".cache" / "bde").glob("*.json"))


@responses.activate
def test_cache_can_be_turned_off(tmp_path):
    """This function checks that ``cache_dir=None`` always asks the service."""
    add_route("favoritas", "favoritas_en")
    client = BdEClient(cache_dir=None)
    client.get_latest([EURIBOR_1Y, EURIBOR_3M])
    client.get_latest([EURIBOR_1Y, EURIBOR_3M])
    assert len(responses.calls) == 2


@responses.activate
def test_zero_ttl_refetches(tmp_path):
    """This function checks that ``cache_ttl=0`` never serves a cached answer."""
    add_route("favoritas", "favoritas_en")
    client = BdEClient(cache_dir=tmp_path, cache_ttl=0)
    client.get_latest([EURIBOR_1Y, EURIBOR_3M])
    client.get_latest([EURIBOR_1Y, EURIBOR_3M])
    assert len(responses.calls) == 2


@responses.activate
def test_errors_are_not_cached(tmp_path):
    """This function checks that a failed request leaves nothing in the cache."""
    add_route("listaSeries", "error_series_missing", status=412)
    client = BdEClient(cache_dir=tmp_path)
    for _ in range(2):
        with pytest.raises(Exception, match="NOPE_XYZ"):
            client.get_metadata("NOPE_XYZ")
    assert len(responses.calls) == 2
    assert not list(tmp_path.glob("*.json"))


@responses.activate
def test_non_json_success_is_not_cached(tmp_path):
    """This function checks that a success that is not JSON is refused each time and never stored."""
    for _ in range(2):
        responses.get(f"{BASE}/favoritas", body="<html></html>", status=200)
    client = BdEClient(cache_dir=tmp_path)
    for _ in range(2):
        with pytest.raises(ValueError, match="not JSON"):
            client.get_latest(EURIBOR_1Y)
    assert len(responses.calls) == 2
    assert not list(tmp_path.glob("*.json"))


@responses.activate
def test_language_is_part_of_the_cache_key(tmp_path):
    """This function checks that English and Spanish answers are cached apart."""
    add_route("listaSeries", "lista_euribor_30m_en")
    add_route("listaSeries", "lista_euribor_30m_es")
    english = BdEClient(cache_dir=tmp_path).get_metadata(EURIBOR_1Y)[0]
    spanish = BdEClient(cache_dir=tmp_path, lang="es").get_metadata(EURIBOR_1Y)[0]
    assert english.units == "Rate"
    assert spanish.units == "Porcentaje"


def test_default_ttl_is_six_hours():
    """This function checks that answers stay fresh for six hours by default."""
    assert DEFAULT_CACHE_TTL == 6 * 3600


# --------------------------------------------------------------------------- #
# Request limit
# --------------------------------------------------------------------------- #


def test_rate_limit_is_one_request_per_second():
    """This function checks that the stated limit is one request per second, marked as the client's choice."""
    assert RATE_LIMIT.interval == pytest.approx(1.0)
    assert RATE_LIMIT.source.startswith("no published limit")


@pytest.mark.parametrize("rate", [None, 0])
def test_default_rate_is_the_limit(rate):
    """This function checks that ``None`` and ``0`` mean the limit's rate, never "no throttle"."""
    client = BdEClient(requests_per_second=rate, cache_dir=None)
    assert client._throttle.interval == pytest.approx(RATE_LIMIT.interval)


def test_slower_rate_is_allowed():
    """This function checks that a caller may slow down below the limit."""
    client = BdEClient(requests_per_second=0.5, cache_dir=None)
    assert client._throttle.interval == pytest.approx(2.0)


def test_faster_rate_raises():
    """This function checks that asking for more than the limit fails at construction."""
    with pytest.raises(RateLimitError, match="exceeds the provider's limit"):
        BdEClient(requests_per_second=2)


@responses.activate
def test_consecutive_requests_are_spaced(sleeps):
    """This function checks that a second request waits out the rest of the one-second gap."""
    add_route("favoritas", "favoritas_en")
    client = BdEClient(cache_dir=None)
    client.get_latest([EURIBOR_1Y, EURIBOR_3M])
    client.get_latest([EURIBOR_1Y, EURIBOR_3M])

    assert len(sleeps) == 1
    assert 0.9 < sleeps[0] <= 1.0


@responses.activate
def test_clients_share_one_budget(sleeps):
    """This function checks that two clients of the same host draw on the same budget."""
    add_route("favoritas", "favoritas_en")
    BdEClient(cache_dir=None).get_latest([EURIBOR_1Y, EURIBOR_3M])
    BdEClient(cache_dir=None).get_latest([EURIBOR_1Y, EURIBOR_3M])
    assert len(sleeps) == 1


@responses.activate
def test_retry_after_is_honoured(sleeps):
    """This function checks that a 429's numeric Retry-After is waited out in full before retrying."""
    responses.get(
        "https://app.bde.es/bierest/resources/srdatosapp/favoritas",
        status=429,
        headers={"Retry-After": "45"},
    )
    add_route("favoritas", "favoritas_en")
    BdEClient(cache_dir=None).get_latest([EURIBOR_1Y, EURIBOR_3M])
    assert 45.0 in sleeps


def test_cli_rejects_a_faster_rate(capsys):
    """This function checks that ``--requests-per-second`` above the limit is a clean CLI error."""
    with pytest.raises(SystemExit) as info:
        main(["--requests-per-second", "5", "latest", EURIBOR_1Y])
    assert info.value.code == 1
    assert "exceeds the provider's limit" in capsys.readouterr().err
