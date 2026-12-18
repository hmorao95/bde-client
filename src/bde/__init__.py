"""This module is a typed Python wrapper for the Banco de España (BdE) statistics web service."""

from __future__ import annotations  # For postponed evaluation of annotations

# Re-export the public surface so callers can do `from bde import BdEClient`
# without reaching into the private submodules.
from bde.client import BdEClient  # For re-exporting the client
from bde.exceptions import (
    BdEError,  # For re-exporting the base error
    BdEHTTPError,  # For re-exporting the HTTP error
    SeriesNotFoundError,  # For re-exporting the unknown-series error
)
from bde.models import (
    LatestValue,  # For re-exporting the latest-value record
    SeriesInfo,  # For re-exporting the series metadata record
)

# Keep in sync with [project.version] in pyproject.toml and CITATION.cff.
__version__ = "0.1.0"

# __all__ defines the supported API and what `from bde import *` exposes.
__all__ = [
    "BdEClient",
    "BdEError",
    "BdEHTTPError",
    "LatestValue",
    "SeriesInfo",
    "SeriesNotFoundError",
    "__version__",
]
