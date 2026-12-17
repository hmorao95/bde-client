"""Tests for the library's logging."""

from __future__ import annotations

import logging

import responses

from tests.conftest import BASE, EURIBOR_1Y, add_route


def test_library_is_silent_by_default():
    """Importing the package only attaches a NullHandler to its logger."""
    log = logging.getLogger("bde")
    assert any(isinstance(h, logging.NullHandler) for h in log.handlers)


@responses.activate
def test_requests_and_summaries_are_logged(client, caplog):
    """Each GET logs its query at DEBUG; each fetch a summary at INFO."""
    add_route("listaSeries", "lista_euribor_30m_en")
    with caplog.at_level(logging.DEBUG, logger="bde"):
        client.get_observations(EURIBOR_1Y, rango="30M")

    assert f"GET listaSeries idioma=en&series={EURIBOR_1Y}&rango=30M" in caplog.text
    assert f"Series {EURIBOR_1Y}: 31 observations" in caplog.text
    info = [r.getMessage() for r in caplog.records if r.levelno == logging.INFO]
    assert info == ["Fetched 31 observations for 1 series"]


@responses.activate
def test_cache_hits_are_logged(tmp_path, caplog):
    """A cache hit is logged at DEBUG, with the URL."""
    from bde import BdEClient

    add_route("listaSeries", "lista_euribor_30m_en")
    client = BdEClient(cache_dir=tmp_path)
    with caplog.at_level(logging.DEBUG, logger="bde"):
        client.get_metadata(EURIBOR_1Y)
        client.get_metadata(EURIBOR_1Y)
    assert f"Cache hit: {BASE}/listaSeries" in caplog.text
