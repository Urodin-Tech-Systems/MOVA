from __future__ import annotations

import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models import Q

from platform_core.tenants.models import Tenant
from shared.ids import uuid7

# Central, neutral organization-type catalogue (Slice C). Values are stable
# codes; labels are presentation only. Add new categories here rather than
# accepting unrestricted free text.
ORGANIZATION_TYPE_CHOICES = [
    ("company", "Company"),
    ("government_public_sector", "Government / public sector"),
    ("nonprofit", "Non-profit organization"),
    ("educational_institution", "Educational institution"),
    ("healthcare_organization", "Healthcare organization"),
    ("religious_organization", "Religious organization"),
    ("cooperative", "Cooperative"),
    ("partnership", "Partnership"),
    ("sole_proprietorship", "Sole proprietorship"),
    ("other", "Other"),
]

COUNTRY_CODE_RE = re.compile(r"^[A-Z]{2}$")
CURRENCY_CODE_RE = re.compile(r"^[A-Z]{3}$")
LOCALE_RE = re.compile(r"^[A-Za-z]{2,3}([_-][A-Za-z0-9]{2,8})*$")
PHONE_RE = re.compile(r"^[+()\-.\s\d]{7,32}$")


def validate_timezone(value: str) -> None:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, KeyError) as exc:
        raise ValidationError(
            "Enter a valid IANA timezone, for example Africa/Blantyre."
        ) from exc


def validate_country_code(value: str) -> None:
    if not COUNTRY_CODE_RE.match(value or ""):
        raise ValidationError("Enter an ISO 3166-1 alpha-2 country code, for example MW.")


def validate_currency_code(value: str) -> None:
    if not CURRENCY_CODE_RE.match(value or ""):
        raise ValidationError("Enter an ISO 4217 three-letter currency code, for example MWK.")


def validate_locale(value: str) -> None:
    if not LOCALE_RE.match(value or ""):
        raise ValidationError("Enter a valid locale code, for example en or en-GB.")


class Organization(models.Model):
    """Legal or operational entity inside a tenant."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        ARCHIVED = "archived", "Archived"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="organizations")
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=64)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    # Slice C profile fields: all optional so existing records stay valid.
    organization_type = models.CharField(
        max_length=64, choices=ORGANIZATION_TYPE_CHOICES, null=True, blank=True
    )
    registration_number = models.CharField(max_length=64, null=True, blank=True)
    email = models.EmailField(max_length=254, null=True, blank=True)
    phone = models.CharField(
        max_length=32,
        null=True,
        blank=True,
        validators=[RegexValidator(PHONE_RE, "Enter a valid telephone number.")],
    )
    address_line1 = models.CharField(max_length=255, null=True, blank=True)
    address_line2 = models.CharField(max_length=255, null=True, blank=True)
    city = models.CharField(max_length=128, null=True, blank=True)
    region = models.CharField(max_length=128, null=True, blank=True)
    postal_code = models.CharField(max_length=32, null=True, blank=True)
    country = models.CharField(
        max_length=2, null=True, blank=True, validators=[validate_country_code]
    )
    timezone = models.CharField(
        max_length=64, null=True, blank=True, validators=[validate_timezone]
    )
    base_currency = models.CharField(
        max_length=3, null=True, blank=True, validators=[validate_currency_code]
    )
    fiscal_year_start_month = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(12)],
    )
    locale = models.CharField(
        max_length=32, null=True, blank=True, validators=[validate_locale]
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organizations"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "code"], name="uniq_organization_tenant_code"
            ),
            models.CheckConstraint(
                condition=Q(country__isnull=True) | Q(country__regex=r"^[A-Z]{2}$"),
                name="organization_country_alpha2",
            ),
            models.CheckConstraint(
                condition=Q(base_currency__isnull=True)
                | Q(base_currency__regex=r"^[A-Z]{3}$"),
                name="organization_currency_alpha3",
            ),
            models.CheckConstraint(
                condition=Q(fiscal_year_start_month__isnull=True)
                | (Q(fiscal_year_start_month__gte=1) & Q(fiscal_year_start_month__lte=12)),
                name="organization_fiscal_month_range",
            ),
        ]

    def clean(self) -> None:
        super().clean()
        # Empty strings mean "not configured"; normalize before validating.
        for field_name in (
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
            "locale",
        ):
            if getattr(self, field_name) == "":
                setattr(self, field_name, None)
        if self.timezone:
            validate_timezone(self.timezone)
        if self.country:
            validate_country_code(self.country)
        if self.base_currency:
            validate_currency_code(self.base_currency)
        if self.locale:
            validate_locale(self.locale)

    def __str__(self) -> str:
        return f"{self.name} ({self.code})"


class Site(models.Model):
    """Foundation probe for an organization-scoped record.

    This is intentionally minimal. The full organization CMS (sites, warehouses,
    cost centres, etc.) is Phase 1 scope.
    """

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="sites")
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="sites"
    )
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=64)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "sites"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "organization", "code"],
                name="uniq_site_tenant_org_code",
            )
        ]

    def __str__(self) -> str:
        return self.name
