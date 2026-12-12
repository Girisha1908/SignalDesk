"""Shared business logic. MCP tools and web routes both call these functions.

Rules:
- Every function takes workspace_id and filters every query by it.
- Every write records an activity row (see activity.record).
- Functions flush but never commit; the caller owns the transaction.
"""


class ServiceError(ValueError):
    """A problem the caller can fix (bad input, unknown id). The message is
    safe to show to Claude or a person."""


class NotFound(ServiceError):
    """An id that does not exist in this workspace."""
