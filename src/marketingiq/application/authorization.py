from enum import StrEnum

from marketingiq.application.errors import AuthorizationError
from marketingiq.application.tenant import TenantContext
from marketingiq.domain.models import MembershipRole


class Permission(StrEnum):
    READ = "READ"
    WRITE_CATALOG = "WRITE_CATALOG"
    IMPORT_COMPANIES = "IMPORT_COMPANIES"
    RUN_PUBLIC_RESEARCH = "RUN_PUBLIC_RESEARCH"
    RUN_EXTERNAL_RESEARCH = "RUN_EXTERNAL_RESEARCH"
    REVIEW_INTELLIGENCE = "REVIEW_INTELLIGENCE"
    RUN_FIT_ASSESSMENT = "RUN_FIT_ASSESSMENT"
    RUN_QUALIFICATION = "RUN_QUALIFICATION"
    MANAGE_BUYER_ROLES = "MANAGE_BUYER_ROLES"
    SPEND_PROVIDER_CREDITS = "SPEND_PROVIDER_CREDITS"
    GENERATE_CAMPAIGN_DRAFT = "GENERATE_CAMPAIGN_DRAFT"
    REVIEW_CAMPAIGN_DRAFT = "REVIEW_CAMPAIGN_DRAFT"
    SEND_OUTBOUND_EMAIL = "SEND_OUTBOUND_EMAIL"
    MANAGE_OUTBOUND_SUPPRESSIONS = "MANAGE_OUTBOUND_SUPPRESSIONS"
    RECORD_ENGAGEMENT = "RECORD_ENGAGEMENT"
    MANAGE_PIPELINE = "MANAGE_PIPELINE"
    MANAGE_AUTOMATION_POLICIES = "MANAGE_AUTOMATION_POLICIES"


ROLE_PERMISSIONS = {
    MembershipRole.ORGANIZATION_ADMIN: frozenset(Permission),
    MembershipRole.MARKETING_USER: frozenset(
        {
            Permission.READ,
            Permission.WRITE_CATALOG,
            Permission.RUN_PUBLIC_RESEARCH,
            Permission.RUN_FIT_ASSESSMENT,
            Permission.RUN_QUALIFICATION,
            Permission.SPEND_PROVIDER_CREDITS,
            Permission.GENERATE_CAMPAIGN_DRAFT,
            Permission.REVIEW_CAMPAIGN_DRAFT,
            Permission.SEND_OUTBOUND_EMAIL,
            Permission.MANAGE_OUTBOUND_SUPPRESSIONS,
            Permission.RECORD_ENGAGEMENT,
            Permission.MANAGE_PIPELINE,
        }
    ),
    MembershipRole.READ_ONLY: frozenset({Permission.READ}),
}


def has_permission(tenant: TenantContext, permission: Permission) -> bool:
    """The role's permissions plus what User access grants (running the agent)."""
    if permission in ROLE_PERMISSIONS[tenant.role]:
        return True
    from marketingiq.application.access import granted

    return permission.value in granted(tenant)


def require_permission(tenant: TenantContext, permission: Permission) -> None:
    if not has_permission(tenant, permission):
        raise AuthorizationError("Your organization role does not permit this action")
    if permission == Permission.SEND_OUTBOUND_EMAIL:
        from marketingiq.application.access import can_send

        if not can_send(tenant):
            raise AuthorizationError("SENDING_NOT_ALLOWED")