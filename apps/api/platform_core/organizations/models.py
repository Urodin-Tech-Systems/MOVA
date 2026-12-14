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
        raise ValidationError("Enter a valid IANA timezone, for example Africa/Blantyre.") from exc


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
    locale = models.CharField(max_length=32, null=True, blank=True, validators=[validate_locale])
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
                condition=Q(base_currency__isnull=True) | Q(base_currency__regex=r"^[A-Z]{3}$"),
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
    organization = models.ForeignKey(Organization, on_delete=models.PROTECT, related_name="sites")
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=64)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    home_unit = models.ForeignKey(
        "OrganizationalUnit",
        on_delete=models.PROTECT,
        related_name="sites",
        null=True,
        blank=True,
    )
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

    def clean(self) -> None:
        super().clean()
        if self.home_unit_id:
            home = self.home_unit
            if self.organization_id and home.organization_id != self.organization_id:
                raise ValidationError(
                    {"home_unit": "Home unit must belong to the site organization."}
                )
            if self.tenant_id and home.tenant_id != self.tenant_id:
                raise ValidationError({"home_unit": "Home unit must belong to the site tenant."})
        if self.organization_id and self.organization.tenant_id != self.tenant_id:
            raise ValidationError({"organization": "Organization must belong to the site tenant."})

    def __str__(self) -> str:
        return self.name


# --- Increment 1.2-D1: organisational structure (ADR-028/033) ---

UNIT_TYPE_SEED = [
    # code, label, can_contain, is_cost_bearing, is_location
    ("legal_entity", "Legal entity", True, True, False),
    ("division", "Division", True, True, False),
    ("department", "Department", True, True, False),
    ("unit", "Unit", True, True, False),
    ("region", "Region", True, False, True),
    ("district", "District", True, False, True),
    ("branch", "Branch", True, True, True),
    ("site", "Site", True, False, True),
    ("warehouse", "Warehouse", True, False, True),
    ("cost_centre", "Cost centre", False, True, False),
    # Interim scoping bridge only; Projects & Grants is a first-class domain (ADR-036).
    ("project", "Project (interim)", True, True, False),
]


class UnitType(models.Model):
    """Platform-seeded unit-type catalogue (ADR-028). Codes are immutable."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    code = models.CharField(max_length=64, unique=True)
    label = models.CharField(max_length=128)
    description = models.TextField(blank=True)
    can_contain = models.BooleanField(default=True)
    is_cost_bearing = models.BooleanField(default=False)
    is_location = models.BooleanField(default=False)
    is_system = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organization_unit_types"
        ordering = ["code"]

    def __str__(self) -> str:
        return self.code


class OrganizationalUnit(models.Model):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        RETIRED = "retired", "Retired"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(
        Tenant, on_delete=models.PROTECT, related_name="organizational_units"
    )
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="organizational_units"
    )
    unit_type = models.ForeignKey(UnitType, on_delete=models.PROTECT, related_name="units")
    code = models.CharField(max_length=64)
    name = models.CharField(max_length=255)
    status = models.CharField(max_length=32, choices=Status.choices, default=Status.ACTIVE)
    # ADR-029 sensitive boundary (D2): blocks *inherited* sensitive reach
    # crossing this unit. Changes are Tier-2 (ADR-034); current value alone
    # is not historical evidence -- audit snapshots capture path state.
    sensitive_boundary = models.BooleanField(default=False, db_default=False)
    version = models.PositiveIntegerField(default=1, db_default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "organizational_units"
        ordering = ["organization_id", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["tenant", "organization", "code"],
                condition=Q(status__in=["active", "suspended"]),
                name="uniq_active_unit_code_per_org",
            )
        ]

    def clean(self) -> None:
        super().clean()
        if self.organization_id and self.organization.tenant_id != self.tenant_id:
            raise ValidationError({"organization": "Organization must belong to the unit tenant."})

    def __str__(self) -> str:
        return f"{self.code} ({self.name})"


class UnitPlacement(models.Model):
    """Effective-dated structural containment edge. Half-open [from, to)."""

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="unit_placements")
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="unit_placements"
    )
    unit = models.ForeignKey(
        OrganizationalUnit, on_delete=models.PROTECT, related_name="placements"
    )
    parent_unit = models.ForeignKey(
        OrganizationalUnit,
        on_delete=models.PROTECT,
        related_name="child_placements",
        null=True,
        blank=True,
    )
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField(null=True, blank=True)
    reason = models.TextField(blank=True)
    recorded_by = models.ForeignKey(
        "identity.User",
        on_delete=models.SET_NULL,
        related_name="unit_placements_recorded",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "unit_placements"
        ordering = ["unit_id", "valid_from"]
        indexes = [
            models.Index(
                fields=["tenant", "organization", "parent_unit", "valid_from"],
                name="idx_placement_parent_valid",
            ),
            models.Index(fields=["unit", "valid_from"], name="idx_placement_unit_valid"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(valid_to__isnull=True) | Q(valid_to__gt=models.F("valid_from")),
                name="placement_valid_range",
            ),
            models.CheckConstraint(
                condition=Q(parent_unit__isnull=True) | ~Q(parent_unit=models.F("unit")),
                name="placement_not_self_parent",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.unit_id} under {self.parent_unit_id} from {self.valid_from}"


class UnitRelationship(models.Model):
    """Typed non-structural link between units. Never affects containment."""

    class RelationshipType(models.TextChoices):
        SUPPORTS = "supports", "Supports"
        OPERATES = "operates", "Operates"
        SERVES = "serves", "Serves"
        HOSTS = "hosts", "Hosts"
        FUNDED_BY = "funded_by", "Funded by"
        ADMINISTRATIVELY_ATTACHED_TO = (
            "administratively_attached_to",
            "Administratively attached to",
        )
        FUNCTIONAL_FOR = "functional_for", "Functional for"

    id = models.UUIDField(primary_key=True, default=uuid7, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="unit_relationships")
    organization = models.ForeignKey(
        Organization, on_delete=models.PROTECT, related_name="unit_relationships"
    )
    from_unit = models.ForeignKey(
        OrganizationalUnit, on_delete=models.PROTECT, related_name="relationships_from"
    )
    to_unit = models.ForeignKey(
        OrganizationalUnit, on_delete=models.PROTECT, related_name="relationships_to"
    )
    relationship_type = models.CharField(max_length=48, choices=RelationshipType.choices)
    valid_from = models.DateTimeField()
    valid_to = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True)
    created_by = models.ForeignKey(
        "identity.User",
        on_delete=models.SET_NULL,
        related_name="unit_relationships_created",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "unit_relationships"
        ordering = ["from_unit_id", "relationship_type"]
        constraints = [
            models.CheckConstraint(
                condition=Q(valid_to__isnull=True) | Q(valid_to__gt=models.F("valid_from")),
                name="relationship_valid_range",
            )
        ]

    def clean(self) -> None:
        super().clean()
        for f in ("from_unit", "to_unit"):
            obj = getattr(self, f, None)
            if obj is not None and obj.organization_id != self.organization_id:
                raise ValidationError({f: "Unit must belong to the relationship organization."})
        if self.valid_to and self.valid_from and self.valid_to <= self.valid_from:
            raise ValidationError({"valid_to": "Valid-to must be after valid-from."})
