"""Make sure someone can approve new sign-ups.

Run after migrations. If no platform owner (super admin) exists yet, the first admin of the
oldest organization (the operator's own, from before sign-ups existed) becomes the owner.
Prints only counts and a masked email.
"""

from __future__ import annotations

import json

from sqlalchemy import func, select

from marketingiq.domain.models import MembershipRole, Organization, OrganizationMembership, User
from marketingiq.infrastructure.database import create_database_engine, create_session_factory


def _mask(email: str) -> str:
    local, _, domain = email.partition("@")
    return f"{local[:2]}***@{domain}"


def main() -> None:
    engine = create_database_engine()
    with create_session_factory(engine)() as session:
        owners = session.scalar(
            select(func.count(User.id)).where(User.is_super_admin.is_(True))
        ) or 0
        granted = None
        if owners == 0:
            first = session.execute(
                select(User)
                .join(OrganizationMembership, OrganizationMembership.user_id == User.id)
                .join(Organization, Organization.id == OrganizationMembership.organization_id)
                .where(
                    OrganizationMembership.role == MembershipRole.ORGANIZATION_ADMIN,
                    Organization.uses_platform_mailbox.is_(True),
                    User.is_active.is_(True),
                )
                .order_by(Organization.created_at, OrganizationMembership.created_at)
            ).scalars().first()
            if first is not None:
                first.is_super_admin = True
                session.commit()
                granted = _mask(first.email)
                owners = 1
    print(json.dumps({"platform_owners": owners, "granted_to": granted}, sort_keys=True))


if __name__ == "__main__":
    main()
