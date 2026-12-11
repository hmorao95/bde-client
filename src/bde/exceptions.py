"""Exception types raised by the :mod:`bde` package."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


class BdEError(Exception):
    """Base class for all errors raised by this package."""


class BdEHTTPError(BdEError):
    """Raised when the BdE web service answers with a non-success status code."""

    def __init__(self, status_code: int, url: str, message: str = "") -> None:
        """Store request context alongside the human-readable message.

        Args:
            status_code: HTTP status code returned by the service.
            url: URL that produced the error.
            message: Optional detail extracted from the response body (the
                service's ``errMsgDebug`` when it sends one).
        """
        # Kept as attributes so callers can branch on them programmatically
        # instead of parsing the formatted message.
        self.status_code = status_code
        self.url = url
        self.detail = message
        # Only append the body detail when there is one, to avoid a dangling ": ".
        detail = f": {message}" if message else ""
        super().__init__(f"BdE request to {url} failed [{status_code}]{detail}")


class SeriesNotFoundError(BdEError):
    """Raised when one or more requested series codes do not exist at the BdE."""

    def __init__(self, codes: Iterable[str]) -> None:
        """Record the missing series codes.

        Args:
            codes: The series codes the service reported as unknown.
        """
        # Retained so callers catching the error know which codes were missing.
        self.codes = tuple(codes)
        super().__init__(f"Unknown BdE series code(s): {', '.join(self.codes)}")
