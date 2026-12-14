from django.urls import path

from platform_core.api.assignments import AssignmentListCreateView, AssignmentRevokeView
from platform_core.api.auth import LoginView, LogoutView, SessionView
from platform_core.api.catalog import PermissionCatalogView
from platform_core.api.context import ContextView
from platform_core.api.health import HealthLiveView, HealthReadyView
from platform_core.api.organization_profile import OrganizationProfileView
from platform_core.api.roles import RoleListCreateView, RolePermissionUpdateView
from platform_core.api.sites import SiteListCreateView
from platform_core.api.structure import (
    RelationshipListCreateView,
    TreeView,
    UnitDetailView,
    UnitListCreateView,
    UnitMoveView,
    UnitTypeListView,
)
from platform_core.api.unit_assignments import (
    AssignmentEndView,
    OrganizationMembersView,
    ReportingListCreateView,
)
from platform_core.api.unit_assignments import (
    AssignmentListCreateView as UnitAssignmentListCreateView,
)

urlpatterns = [
    path("health/live", HealthLiveView.as_view(), name="health-live"),
    path("health/ready", HealthReadyView.as_view(), name="health-ready"),
    path("auth/login", LoginView.as_view(), name="auth-login"),
    path("auth/logout", LogoutView.as_view(), name="auth-logout"),
    path("auth/session", SessionView.as_view(), name="auth-session"),
    path("context", ContextView.as_view(), name="context"),
    path("organization/profile", OrganizationProfileView.as_view(), name="organization-profile"),
    path("permissions", PermissionCatalogView.as_view(), name="permission-catalog"),
    path("roles", RoleListCreateView.as_view(), name="role-list-create"),
    path(
        "roles/<uuid:role_id>/permissions",
        RolePermissionUpdateView.as_view(),
        name="role-permissions",
    ),
    path(
        "assignments",
        AssignmentListCreateView.as_view(),
        name="assignment-list-create",
    ),
    path(
        "assignments/<uuid:assignment_id>/revoke",
        AssignmentRevokeView.as_view(),
        name="assignment-revoke",
    ),
    path("sites", SiteListCreateView.as_view(), name="site-list-create"),
    path("organization/unit-types", UnitTypeListView.as_view(), name="unit-types"),
    path("organization/units", UnitListCreateView.as_view(), name="units"),
    path("organization/structure/tree", TreeView.as_view(), name="structure-tree"),
    path("organization/units/<uuid:unit_id>", UnitDetailView.as_view(), name="unit-detail"),
    path("organization/units/<uuid:unit_id>/move", UnitMoveView.as_view(), name="unit-move"),
    path(
        "organization/unit-relationships",
        RelationshipListCreateView.as_view(),
        name="unit-relationships",
    ),
    path(
        "organization/unit-assignments",
        UnitAssignmentListCreateView.as_view(),
        name="unit-assignments",
    ),
    path(
        "organization/unit-assignments/<uuid:assignment_id>/end",
        AssignmentEndView.as_view(),
        name="unit-assignment-end",
    ),
    path("organization/reporting-lines", ReportingListCreateView.as_view(), name="reporting-lines"),
    path("organization/members", OrganizationMembersView.as_view(), name="organization-members"),
]
