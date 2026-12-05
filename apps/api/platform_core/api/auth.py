from __future__ import annotations

import logging

from django.contrib.auth import authenticate, login, logout
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import ensure_csrf_cookie
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.api.context import (
    SessionSchema,
    UserSchema,
    build_context_payload,
    serialize_user,
)
from platform_core.audit.service import record_audit_event
from platform_core.identity.models import TenantMembership
from platform_core.tenants.context import tenant_context, user_context

logger = logging.getLogger("mova.auth")


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(trim_whitespace=False, write_only=True)


class LoginResponseSerializer(serializers.Serializer):
    user = UserSchema()
    csrf_token = serializers.CharField()


def _record_auth_event(request, user, action: str) -> None:
    tenant = getattr(request, "tenant", None)
    if tenant is None:
        from platform_core.tenants.models import Tenant

        with user_context(user.pk):
            membership = (
                TenantMembership.objects.filter(user=user, is_active=True)
                .order_by("created_at")
                .first()
            )
        if membership is None:
            return
        with tenant_context(membership.tenant_id):
            tenant = Tenant.objects.filter(
                id=membership.tenant_id, status=Tenant.Status.ACTIVE
            ).first()
    if tenant is None:
        return

    try:
        with tenant_context(tenant.id):
            record_audit_event(
                tenant=tenant,
                actor=user,
                action=action,
                target_type="user",
                target_id=user.id,
                after={"email": user.email},
                correlation_id=getattr(request, "correlation_id", ""),
                source="auth",
            )
    except Exception:  # noqa: BLE001 - audit failure must not expose auth details
        logger.exception("failed to record authentication audit event")


class LoginView(APIView):
    authentication_classes: list = []
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["auth"],
        request=LoginSerializer,
        responses={200: LoginResponseSerializer},
        description="Authenticate with email and password using the session cookie.",
    )
    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        # DRF's CSRF-exempt view is marked processed by Django's middleware.
        # Reset the flag so the login endpoint still checks the token.
        request._request.csrf_processing_done = False
        SessionAuthentication().enforce_csrf(request)
        user = authenticate(
            request=request._request,
            username=serializer.validated_data["email"],
            password=serializer.validated_data["password"],
        )
        if user is None:
            logger.warning("failed login attempt")
            raise AuthenticationFailed("Invalid email or password.")
        login(request._request, user)
        _record_auth_event(request, user, "auth.login")
        return Response(
            {
                "user": serialize_user(user),
                "csrf_token": get_token(request._request),
            }
        )


class LogoutView(APIView):
    permission_classes = [IsAuthenticated]

    @extend_schema(
        tags=["auth"],
        request=None,
        responses={204: None},
        description="End the current session.",
    )
    def post(self, request):
        _record_auth_event(request, request.user, "auth.logout")
        logout(request._request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class SessionView(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [AllowAny]

    @extend_schema(
        tags=["auth"],
        responses={200: SessionSchema},
        description=(
            "Return the current session context and set the CSRF cookie. "
            "Anonymous callers receive an unauthenticated payload."
        ),
    )
    @method_decorator(ensure_csrf_cookie)
    def get(self, request):
        if not request.user.is_authenticated:
            return Response({"authenticated": False, "csrf_token": get_token(request._request)})
        payload = build_context_payload(request)
        payload["authenticated"] = True
        payload["csrf_token"] = get_token(request._request)
        return Response(payload)
