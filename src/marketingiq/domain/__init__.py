"""Domain model and provider ports."""

from sqlalchemy import CheckConstraint

from marketingiq.domain.accounts import (  # noqa: F401
    OrganizationDataKey,
    OrganizationInvite,
    OrganizationMailbox,
)
from marketingiq.domain.agent import AgentRun, ScheduledSend  # noqa: F401,E402
from marketingiq.domain.employee import (  # noqa: F401
    EmployeeMessage,
    EmployeeReport,
    MarketingEmployee,
)
from marketingiq.domain.media import ProductMedia  # noqa: F401
from marketingiq.domain.meetings import (  # noqa: F401
    BookingSettings,
    CalendarConnection,
    Meeting,
)
from marketingiq.domain.models import *  # noqa: F403
from marketingiq.domain.models import Base
from marketingiq.domain.opportunities import Opportunity, OpportunityProfile  # noqa: F401
from marketingiq.domain.outreach_plans import ContactConsent, OutreachSequenceStep  # noqa: F401
from marketingiq.domain.signatures import EmailSignature  # noqa: F401
from marketingiq.domain.whatsapp import (  # noqa: F401
    WhatsAppConnection,
    WhatsAppConversation,
    WhatsAppMessage,
)


def _namespace_check_constraints() -> None:
    """MySQL requires CHECK constraint names to be unique across the database schema."""
    used: set[str] = set()
    for table in Base.metadata.sorted_tables:
        for constraint in table.constraints:
            if not isinstance(constraint, CheckConstraint) or not constraint.name:
                continue
            name = str(constraint.name)
            if name in used:
                name = f"{table.name}_{name}"
            if name in used:
                name = f"{table.name}_{name}_{len(used)}"
            constraint.name = name[:64]
            used.add(constraint.name)


_namespace_check_constraints()
