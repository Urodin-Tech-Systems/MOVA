"""Reset acting-as attribution context after every request (D3.2).

HasActionPermission sets the contextvar from the evaluated decision;
this middleware guarantees it can never leak to a later request served
by the same thread.
"""

from __future__ import annotations

from platform_core.audit.service import reset_acting_context, set_acting_context


class ActingContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = set_acting_context(None, None, None)
        try:
            return self.get_response(request)
        finally:
            reset_acting_context(token)
