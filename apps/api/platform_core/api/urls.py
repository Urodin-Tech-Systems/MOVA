from django.urls import path

from platform_core.api.assignments import (
    AssignmentListCreateView,
    AssignmentRevokeView,
    AssignmentSuspendView,
)
from platform_core.api.auth import LoginView, LogoutView, SessionView
from platform_core.api.catalog import PermissionCatalogView
from platform_core.api.context import ContextView
from platform_core.api.delegations import (
    DelegationGrantAcceptView,
    DelegationGrantDetailView,
    DelegationGrantListCreateView,
    DelegationGrantReactivateView,
    DelegationGrantRevokeView,
    DelegationGrantSuspendView,
    DelegationGrantWithdrawView,
)
from platform_core.api.governance import (
    EffectiveAccessView,
    GovernanceApplyView,
    GovernanceApproveView,
    GovernanceCancelView,
    GovernanceListCreateView,
    GovernanceRejectView,
)
from platform_core.api.health import HealthLiveView, HealthReadyView
from platform_core.api.organization_profile import OrganizationProfileView
from platform_core.api.roles import (
    RoleArchiveView,
    RoleDetailView,
    RoleListCreateView,
    RolePermissionUpdateView,
)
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
from platform_core.workflow.api import (
    DefinitionDetailView,
    DefinitionListCreateView,
    VersionActivateView,
    VersionDetailView,
    VersionHistoryView,
    VersionListCreateView,
    VersionPublishView,
    VersionRetireView,
    VersionSimulateView,
    VersionValidateView,
    VersionWithdrawView,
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
    path("workflows", DefinitionListCreateView.as_view(), name="workflow-definition-list-create"),
    path(
        "workflows/<uuid:definition_id>",
        DefinitionDetailView.as_view(),
        name="workflow-definition-detail",
    ),
    path(
        "workflows/<uuid:definition_id>/versions",
        VersionListCreateView.as_view(),
        name="workflow-version-list-create",
    ),
    path(
        "workflow-versions/<uuid:version_id>",
        VersionDetailView.as_view(),
        name="workflow-version-detail",
    ),
    path(
        "workflow-versions/<uuid:version_id>/validate",
        VersionValidateView.as_view(),
        name="workflow-version-validate",
    ),
    path(
        "workflow-versions/<uuid:version_id>/simulate",
        VersionSimulateView.as_view(),
        name="workflow-version-simulate",
    ),
    path(
        "workflow-versions/<uuid:version_id>/publish",
        VersionPublishView.as_view(),
        name="workflow-version-publish",
    ),
    path(
        "workflow-versions/<uuid:version_id>/activate",
        VersionActivateView.as_view(),
        name="workflow-version-activate",
    ),
    path(
        "workflow-versions/<uuid:version_id>/retire",
        VersionRetireView.as_view(),
        name="workflow-version-retire",
    ),
    path(
        "workflow-versions/<uuid:version_id>/withdraw",
        VersionWithdrawView.as_view(),
        name="workflow-version-withdraw",
    ),
    path(
        "workflow-versions/<uuid:version_id>/history",
        VersionHistoryView.as_view(),
        name="workflow-version-history",
    ),
    path("roles", RoleListCreateView.as_view(), name="role-list-create"),
    path("roles/<uuid:role_id>", RoleDetailView.as_view(), name="role-detail"),
    path("roles/<uuid:role_id>/archive", RoleArchiveView.as_view(), name="role-archive"),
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
    path(
        "assignments/<uuid:assignment_id>/suspend",
        AssignmentSuspendView.as_view(),
        name="assignment-suspend",
    ),
    path(
        "authorization/effective-access",
        EffectiveAccessView.as_view(),
        name="effective-access",
    ),
    path(
        "authorization/governance-changes",
        GovernanceListCreateView.as_view(),
        name="governance-changes",
    ),
    path(
        "authorization/governance-changes/<uuid:change_id>/approve",
        GovernanceApproveView.as_view(),
        name="governance-approve",
    ),
    path(
        "authorization/governance-changes/<uuid:change_id>/reject",
        GovernanceRejectView.as_view(),
        name="governance-reject",
    ),
    path(
        "authorization/governance-changes/<uuid:change_id>/cancel",
        GovernanceCancelView.as_view(),
        name="governance-cancel",
    ),
    path(
        "authorization/governance-changes/<uuid:change_id>/apply",
        GovernanceApplyView.as_view(),
        name="governance-apply",
    ),
    path(
        "delegation-grants",
        DelegationGrantListCreateView.as_view(),
        name="delegation-grant-list-create",
    ),
    path(
        "delegation-grants/<uuid:grant_id>",
        DelegationGrantDetailView.as_view(),
        name="delegation-grant-detail",
    ),
    path(
        "delegation-grants/<uuid:grant_id>/accept",
        DelegationGrantAcceptView.as_view(),
        name="delegation-grant-accept",
    ),
    path(
        "delegation-grants/<uuid:grant_id>/suspend",
        DelegationGrantSuspendView.as_view(),
        name="delegation-grant-suspend",
    ),
    path(
        "delegation-grants/<uuid:grant_id>/reactivate",
        DelegationGrantReactivateView.as_view(),
        name="delegation-grant-reactivate",
    ),
    path(
        "delegation-grants/<uuid:grant_id>/revoke",
        DelegationGrantRevokeView.as_view(),
        name="delegation-grant-revoke",
    ),
    path(
        "delegation-grants/<uuid:grant_id>/withdraw",
        DelegationGrantWithdrawView.as_view(),
        name="delegation-grant-withdraw",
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
