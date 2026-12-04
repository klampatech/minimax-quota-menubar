"""Exceptions raised by the quota client."""

from __future__ import annotations


class QuotaError(Exception):
    """MiniMax refused the quota request, or answered with something unusable."""


class QuotaAuthError(QuotaError):
    """The API key was rejected (invalid / expired / wrong key type)."""
