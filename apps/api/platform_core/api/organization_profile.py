"""Organization profile read/update endpoint (Slice C).

The target organization is resolved only from verified server-side context
(TenantContextMiddleware + HasActionPermission). Client-supplied tenant or
organization identifiers in the body are never trusted; writable fields are
an explicit allow-list, so id/tenant/code/status/timestamps cannot change.
"""
from __future__ import annotations

from django.db import transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from platform_core.audit.service import record_audit_event
from platform_core.authorization.permissions import (
    ACTION_ORGANIZATION_READ,
    ACTION_ORGANIZATION_UPDATE,
    HasActionPermission,
    HasTenantContext,
)
from platform_core.events.service import enqueue_event
from platform_core.organizations.models import (
    ORGANIZATION_TYPE_CHOICES,
    Organization,
    validate_country_code,
    validate_currency_code,
    validate_locale,
    validate_timezone,
)
from platform_core.tenants.context import tenant_context

WRITABLE_FIELDS = (
    "name",
    "organization_type",
    "registration_number",
    "email",
    "phone",
    "address_line1",
    "address_line2",
    "city",
    "region",
    "postal_code",
    "country",
    "timezone",
    "base_currency",
    "fiscal_year_start_month",
    "locale",
)


def serialize_profile(organization: Organization) -> dict:
    profile = {
        "id": str(organization.id),
        "name": organization.name,
        "code": organization.code,
        "status": organization.status,
    }
    for field in WRITABLE_FIELDS[1:]:
        profile[field] = getattr(organization, field)
    return profile


class OrganizationProfileSchema(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    code = serializers.CharField()
    status = serializers.CharField()
    organization_type = serializers.CharField(allow_null=True)
    registration_number = serializers.CharField(allow_null=True)
    email = serializers.EmailField(allow_null=True)
    phone = serializers.CharField(allow_null=True)
    address_line1 = serializers.CharField(allow_null=True)
    address_line2 = serializers.CharField(allow_null=True)
    city = serializers.CharField(allow_null=True)
    region = serializers.CharField(allow_null=True)
    postal_code = serializers.CharField(allow_null=True)
    country = serializers.CharField(allow_null=True)
    timezone = serializers.CharField(allow_null=True)
    base_currency = serializers.CharField(allow_null=True)
    fiscal_year_start_month = serializers.IntegerField(allow_null=True)
    locale = serializers.CharField(allow_null=True)


class OrganizationProfileUpdateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255, required=False)
    organization_type = serializers.ChoiceField(
        choices=[code for code, _label in ORGANIZATION_TYPE_CHOICES],
        required=False,
        allow_null=True,
    )
    registration_number = serializers.CharField(
        max_length=64, required=False, allow_null=True, allow_blank=True
    )
    email = serializers.EmailField(
        required=False, allow_null=True, allow_blank=True
    )
    phone = serializers.CharField(
        max_length=32, required=False, allow_null=True, allow_blank=True
    )
    address_line1 = serializers.CharField(
        max_length=255, required=False, allow_null=True, allow_blank=True
    )
    address_line2 = serializers.CharField(
        max_length=255, required=False, allow_null=True, allow_blank=True
    )
    city = serializers.CharField(
        max_length=128, required=False, allow_null=True, allow_blank=True
    )
    region = serializers.CharField(
        max_length=128, required=False, allow_null=True, allow_blank=True
    )
    postal_code = serializers.CharField(
        max_length=32, required=False, allow_null=True, allow_blank=True
    )
    country = serializers.CharField(
        max_length=2,
        required=False,
        allow_null=True,
        allow_blank=True,
        validators=[validate_country_code],
    )
    timezone = serializers.CharField(
        max_length=64,
        required=False,
        allow_null=True,
        allow_blank=True,
        validators=[validate_timezone],
    )
    base_currency = serializers.CharField(
        max_length=3,
        required=False,
        allow_null=True,
        allow_blank=True,
        validators=[validate_currency_code],
    )
    fiscal_year_start_month = serializers.IntegerField(
        required=False, allow_null=True, min_value=1, max_value=12
    )
    locale = serializers.CharField(
        max_length=32,
        required=False,
        allow_null=True,
        allow_blank=True,
        validators=[validate_locale],
    )

    def validate_phone(self, value):
        if value:
            from platform_core.organizations.models import PHONE_RE

            if not PHONE_RE.match(value):
                raise serializers.ValidationError("Enter a valid telephone number.")
        return value

    def validate_name(self, value):
        if value is not None and not str(value).strip():
            raise serializers.ValidationError("This field may not be blank.")
        return value


def _normalize(value):
    # Empty string clears an optional profile field to NULL.
    return None if value == "" else value


class OrganizationProfileView(APIView):
    permission_classes = [IsAuthenticated, HasTenantContext, HasActionPermission]

    def initial(self, request, *args, **kwargs):
        self.required_action = (
            ACTION_ORGANIZATION_READ
            if request.method == "GET"
            else ACTION_ORGANIZATION_UPDATE
        )
        super().initial(request, *args, **kwargs)

    def _active_organization(self, request) -> Organization:
        organization = getattr(request, "organization", None)
        if organization is None:
            raise PermissionDenied("An active organization context is required.")
        return organization

    @extend_schema(
        tags=["organization"],
        responses={200: OrganizationProfileSchema},
        description="Return the active organization's profile.",
    )
    def get(self, request):
        organization = self._active_organization(request)
        with tenant_context(request.tenant.id, organization.id):
            fetched = Organization.objects.get(
                id=organization.id, tenant_id=request.tenant.id
            )
            return Response(serialize_profile(fetched))

    @extend_schema(
        tags=["organization"],
        request=OrganizationProfileUpdateSerializer,
        responses={200: OrganizationProfileSchema},
        description=(
            "Update writable profile fields of the active organization. "
            "Platform-controlled fields are ignored."
        ),
    )
    def patch(self, request):
        organization = self._active_organization(request)
        serializer = OrganizationProfileUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        updates = {
            field: _normalize(value)
            for field, value in serializer.validated_data.items()
        }

        with tenant_context(request.tenant.id, organization.id):
            with transaction.atomic():
                fetched = (
                    Organization.objects.select_for_update()
                    .get(id=organization.id, tenant_id=request.tenant.id)
                )
                before = {
                    field: getattr(fetched, field)
                    for field in updates
                    if getattr(fetched, field) != updates[field]
                }
                if not before:
                    # Unchanged submission: no write, audit or event.
                    return Response(serialize_profile(fetched))

                for field in before:
                    setattr(fetched, field, updates[field])
                fetched.full_clean(exclude=[f for f in WRITABLE_FIELDS if f not in before])
                fetched.save(update_fields=[*before, "updated_at"])

                after = {field: getattr(fetched, field) for field in before}
                record_audit_event(
                    tenant=request.tenant,
                    actor=request.user,
                    action="organization.profile.updated",
                    target_type="organization",
                    target_id=fetched.id,
                    before=before,
                    after=after,
                    correlation_id=getattr(request, "correlation_id", ""),
                    source="api",
                )
                enqueue_event(
                    tenant=request.tenant,
                    event_type="organization.profile.updated",
                    aggregate_type="organization",
                    aggregate_id=fetched.id,
                    payload={
                        "organization_id": str(fetched.id),
                        "changed_fields": sorted(before),
                        "before": before,
                        "after": after,
                    },
                    correlation_id=getattr(request, "correlation_id", ""),
                )
                profile = serialize_profile(fetched)

        return Response(profile, status=status.HTTP_200_OK)
