"""
This module is a runnable tour of bde-client (calls the live BdE web service).

Run with ``uv run python examples/quickstart.py``.
"""

from __future__ import annotations  # For postponed evaluation of annotations

from bde import BdEClient  # For the client the tour uses

EURIBOR_1Y = "D_1NBAF472"  # one-year Euribor, monthly
EURIBOR_3M = "D_DNBAD172"  # three-month Euribor, daily
DEBT = "DTNPDE2010_P0000P_PS_APU"  # general government debt, % of GDP, quarterly

with BdEClient(lang="en") as client:
    # The latest published value of each series.
    print(client.latest_frame([EURIBOR_1Y, EURIBOR_3M]))

    # What a series is: description, units, coverage.
    info = client.get_metadata(EURIBOR_1Y)[0]
    print(info.description, info.units, info.first_date, info.last_date)

    # The full monthly history, in the tidy shape.
    print(client.get_observations(EURIBOR_1Y).tail())

    # A daily series since 2025 (one request per year).
    print(client.get_observations(EURIBOR_3M, start="2025").tail())

    # Two series side by side, one column each.
    print(client.get_observations([EURIBOR_1Y, DEBT], start="2024", wide=True))
