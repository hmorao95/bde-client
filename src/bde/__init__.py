"""A typed Python wrapper for the Banco de España (BdE) statistics web service."""

from __future__ import annotations

# Re-export the public surface so callers can do `from bde import BdEClient`
# without reaching into the private submodules.
from bde.client import BdEClient
from bde.exceptions import BdEError, BdEHTTPError, SeriesNotFoundError
from bde.models import LatestValue, SeriesInfo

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
