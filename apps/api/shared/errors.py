"""Consistent API error envelope."""
from __future__ import annotations

from rest_framework.views import exception_handler

from shared.correlation import get_correlation_id


def mova_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None

    detail = response.data
    if isinstance(detail, dict) and "detail" in detail:
        message = str(detail["detail"])
    elif isinstance(detail, list):
        message = "Validation failed"
    elif isinstance(detail, dict):
        message = "Validation failed"
    else:
        message = str(detail)

    response.data = {
        "error": {
            "code": getattr(exc, "default_code", "error"),
            "message": message,
            "details": detail,
            "correlation_id": get_correlation_id(),
        }
    }
    return response
