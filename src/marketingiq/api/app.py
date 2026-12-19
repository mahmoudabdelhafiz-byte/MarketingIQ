import html
import os
from collections.abc import Generator
from pathlib import Path
from typing import Any

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request, status
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from sqlalchemy.orm import Session

from marketingiq.api.account_routes import register_account_routes
from marketingiq.api.campaign_routes import register_campaign_routes
from marketingiq.api.schemas import (
    Activation,
    CompanyAttach,
    CompanyFactWrite,
    CompanyRelationshipUpdate,
    ContactDiscoveryRequest,
    ContactProviderRequest,
    CsvImport,
    DataSourceWrite,
    EvaluateAllProductsRequest,
    FitAssessmentRequest,
    ICPResponse,
    ICPWrite,
    IntelligenceReview,
    LoginRequest,
    MembershipResponse,
    MeResponse,
    ProductResponse,
    ProductWrite,
    QualificationRequest,
    ResearchRequest,
    TokenResponse,
    VerifyEmailRequest,
)
from marketingiq.application.access import check_request
from marketingiq.application.auth import authenticate, create_access_token, decode_access_token
from marketingiq.application.calendar_tokens import TokenCipher
from marketingiq.application.catalog import CatalogService
from marketingiq.application.companies import CompanyService, EvidenceInput, FactInput, ImportReport
from marketingiq.application.contacts import ContactDiscoveryService
from marketingiq.application.data_keys import make_data_resolver
from marketingiq.application.errors import AuthorizationError, ConflictError, NotFoundError
from marketingiq.application.fit import FitAssessmentService
from marketingiq.application.fit_freshness import FitAssessmentFreshnessService
from marketingiq.application.intelligence import IntelligenceService, ReviewRequest
from marketingiq.application.login_throttle import LoginThrottled, LoginThrottleService
from marketingiq.application.qualification import LeadQualificationService
from marketingiq.application.research import CompanyResearchService, ProviderRegistry
from marketingiq.application.tenant import TenantContext
from marketingiq.application.unsubscribe import (
    InvalidUnsubscribeToken,
    UnsubscribeLinks,
    record_opt_out,
)
from marketingiq.branding import load_brand, render_template
from marketingiq.domain.models import (
    MembershipRole,
    Organization,
    OrganizationMembership,
    ReviewAction,
    User,
)
from marketingiq.infrastructure.database import create_database_engine, create_session_factory
from marketingiq.infrastructure.email_verifiers import ReoonVerifier, ZeroBounceVerifier
from marketingiq.infrastructure.providers import HunterProvider, PublicWebProvider
from marketingiq.infrastructure.schema_status import inspect_database_schema

bearer = HTTPBearer(auto_error=False)
WEB_ROOT = Path(__file__).resolve().parent.parent / "web"
PUBLIC_URL_ENV = "MARKETINGIQ_PUBLIC_URL"
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data: https:; style-src 'self'; script-src 'self'; "
    "connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
)

_ALLOWED_APP_ENVIRONMENTS = {"development", "test", "staging", "production"}
_EXAMPLE_AUTH_SECRET = "replace-with-a-random-development-value"


def _application_environment() -> str:
    value = os.environ.get("APP_ENV", "development").strip().lower()
    if value not in _ALLOWED_APP_ENVIRONMENTS:
        allowed = ", ".join(sorted(_ALLOWED_APP_ENVIRONMENTS))
        raise RuntimeError(f"APP_ENV must be one of: {allowed}")
    return value


def _database_is_ready(engine) -> bool:
    return inspect_database_schema(engine).ready


def create_app(
    database_url: str | None = None,
    auth_secret: str | None = None,
    public_base_url: str | None = None,
) -> FastAPI:
    environment = _application_environment()
    secret = auth_secret or os.environ.get("AUTH_SECRET")
    if not secret or len(secret) < 32:
        raise RuntimeError("AUTH_SECRET must contain at least 32 characters")
    if secret == _EXAMPLE_AUTH_SECRET:
        raise RuntimeError("AUTH_SECRET must not use the example development value")
    engine = create_database_engine(database_url)
    sessions = create_session_factory(engine)
    production = environment == "production"
    app = FastAPI(
        title=f"{load_brand().name} internal API",
        version="1.0.0",
        docs_url=None if production else "/docs",
        redoc_url=None if production else "/redoc",
        openapi_url=None if production else "/openapi.json",
    )
    app.state.environment = environment
    app.state.provider_registry = ProviderRegistry(
        [PublicWebProvider(), HunterProvider(), ReoonVerifier(), ZeroBounceVerifier()],
        resolver=make_data_resolver(TokenCipher(secret)),
    )
    base_url = public_base_url or os.environ.get(PUBLIC_URL_ENV, "").strip()
    app.state.auth_secret = secret
    app.state.public_base_url = base_url or None
    app.state.unsubscribe_links = UnsubscribeLinks(secret, base_url) if base_url else None

    if production:
        @app.middleware("http")
        async def add_production_security_headers(request, call_next):
            response = await call_next(request)
            if not request.url.path.startswith("/media/"):
                # Product images in emails may be cached by mail apps; everything else may not.
                response.headers["Cache-Control"] = "no-store"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
            response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
            return response

    @app.get("/health/live", include_in_schema=False)
    def health_live():
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    def health_ready():
        if not _database_is_ready(engine):
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return {"status": "ok"}

    def session() -> Generator[Session, None, None]:
        with sessions() as value:
            try:
                yield value
                value.commit()
            except Exception:
                value.rollback()
                raise

    def current_user(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
        db: Session = Depends(session),
    ) -> User:
        if credentials is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
        try:
            user_id = decode_access_token(credentials.credentials, secret)
        except jwt.PyJWTError:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token") from None
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
        return user

    def tenant(
        org_id: str,
        request: Request,
        user: User = Depends(current_user),
        db: Session = Depends(session),
        x_organization_id: str | None = Header(default=None),
    ) -> TenantContext:
        if x_organization_id is not None and x_organization_id != org_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Organization context mismatch")
        membership = db.scalar(
            select(OrganizationMembership).where(
                OrganizationMembership.organization_id == org_id,
                OrganizationMembership.user_id == user.id,
            )
        )
        if membership is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
        organization = db.get(Organization, org_id)
        if organization is None or not organization.is_active:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "ORGANIZATION_SUSPENDED")
        if organization.status != "ACTIVE":
            # Requested access and not approved yet, or suspended by the platform owner.
            raise HTTPException(status.HTTP_403_FORBIDDEN, f"ORGANIZATION_{organization.status}")
        context = TenantContext(org_id, user.id, membership.role, membership.access)
        check_request(context, request.method, request.url.path)
        return context

    def service(
        context: TenantContext = Depends(tenant), db: Session = Depends(session)
    ) -> CatalogService:
        return CatalogService(db, context)

    def company_service(
        context: TenantContext = Depends(tenant), db: Session = Depends(session)
    ) -> CompanyService:
        return CompanyService(db, context)

    def research_service(
        context: TenantContext = Depends(tenant), db: Session = Depends(session)
    ) -> CompanyResearchService:
        return CompanyResearchService(db, context, app.state.provider_registry)

    def intelligence_service(
        context: TenantContext = Depends(tenant), db: Session = Depends(session)
    ) -> IntelligenceService:
        return IntelligenceService(db, context)

    def fit_service(
        context: TenantContext = Depends(tenant), db: Session = Depends(session)
    ) -> FitAssessmentService:
        return FitAssessmentService(db, context)

    def fit_freshness_service(
        context: TenantContext = Depends(tenant), db: Session = Depends(session)
    ) -> FitAssessmentFreshnessService:
        return FitAssessmentFreshnessService(db, context)

    def qualification_service(
        context: TenantContext = Depends(tenant), db: Session = Depends(session)
    ) -> LeadQualificationService:
        return LeadQualificationService(db, context)

    def contact_service(context: TenantContext = Depends(tenant), db: Session = Depends(session)):
        return ContactDiscoveryService(db, context, app.state.provider_registry)

    @app.exception_handler(NotFoundError)
    async def not_found(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(AuthorizationError)
    async def forbidden(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=403)

    @app.exception_handler(ConflictError)
    async def conflict(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=409)

    @app.exception_handler(LookupError)
    async def company_not_found(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=404)

    @app.exception_handler(ValueError)
    async def invalid_company_input(_request, error):
        return JSONResponse({"detail": str(error)}, status_code=422)

    @app.post("/api/v1/auth/login", response_model=TokenResponse)
    def login(request: Request, body: LoginRequest, db: Session = Depends(session)):
        address = request.client.host if request.client else None
        throttle = LoginThrottleService(db)
        try:
            throttle.check(body.email, address)
        except LoginThrottled as error:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                "Too many failed sign-in attempts. Try again later.",
                headers={"Retry-After": str(error.retry_after_seconds)},
            ) from None
        user = authenticate(db, body.email, body.password)
        if user is None:
            throttle.record_failure(body.email, address)
            # Persist the failure before the error response rolls the request session back.
            db.commit()
            raise HTTPException(401, "Invalid email or password")
        return TokenResponse(access_token=create_access_token(user, secret))

    @app.get("/api/v1/me", response_model=MeResponse)
    def me(user: User = Depends(current_user), db: Session = Depends(session)):
        memberships = db.scalars(
            select(OrganizationMembership).where(OrganizationMembership.user_id == user.id)
        ).all()
        return MeResponse(
            id=user.id,
            email=user.email,
            full_name=user.full_name,
            email_verified=user.email_verified_at is not None,
            is_super_admin=user.is_super_admin,
            memberships=[
                MembershipResponse(
                    organization_id=item.organization_id,
                    organization_name=item.organization.name if item.organization else None,
                    organization_status=item.organization.status if item.organization else None,
                    plan=item.organization.plan if item.organization else None,
                    role=item.role,
                    access=None if item.role == MembershipRole.ORGANIZATION_ADMIN else item.access,
                )
                for item in memberships
            ],
        )

    prefix = "/api/v1/organizations/{org_id}"

    @app.get(prefix + "/products", response_model=list[ProductResponse])
    def products(svc: CatalogService = Depends(service)):
        return svc.list_products()

    @app.post(prefix + "/products", response_model=ProductResponse, status_code=201)
    def create_product(body: ProductWrite, svc: CatalogService = Depends(service)):
        return svc.create_product(**body.model_dump())

    @app.get(prefix + "/products/{product_id}", response_model=ProductResponse)
    def product(product_id: str, svc: CatalogService = Depends(service)):
        return svc.get_product(product_id)

    @app.put(prefix + "/products/{product_id}", response_model=ProductResponse)
    def update_product(product_id: str, body: ProductWrite, svc: CatalogService = Depends(service)):
        return svc.update_product(product_id, **body.model_dump())

    @app.patch(prefix + "/products/{product_id}/activation", response_model=ProductResponse)
    def activate_product(product_id: str, body: Activation, svc: CatalogService = Depends(service)):
        return svc.set_product_active(product_id, body.active)

    @app.get(prefix + "/products/{product_id}/icps", response_model=list[ICPResponse])
    def icps(product_id: str, svc: CatalogService = Depends(service)):
        return svc.list_icps(product_id)

    @app.post(prefix + "/products/{product_id}/icps", response_model=ICPResponse, status_code=201)
    def create_icp(product_id: str, body: ICPWrite, svc: CatalogService = Depends(service)):
        return svc.create_icp(product_id, **body.model_dump())

    @app.get(prefix + "/icps/{icp_id}", response_model=ICPResponse)
    def icp(icp_id: str, svc: CatalogService = Depends(service)):
        return svc.get_icp(icp_id)

    @app.put(prefix + "/icps/{icp_id}", response_model=ICPResponse)
    def update_icp(icp_id: str, body: ICPWrite, svc: CatalogService = Depends(service)):
        return svc.update_icp(icp_id, **body.model_dump())

    @app.patch(prefix + "/icps/{icp_id}/activation", response_model=ICPResponse)
    def activate_icp(icp_id: str, body: Activation, svc: CatalogService = Depends(service)):
        return svc.set_icp_active(icp_id, body.active)

    @app.get(prefix + "/companies")
    def companies(svc: CompanyService = Depends(company_service)):
        return [_company_output(item) for item in svc.list_companies()]

    @app.post(prefix + "/companies", status_code=201)
    def attach_company(body: CompanyAttach, svc: CompanyService = Depends(company_service)):
        values = body.model_dump()
        shared = {
            key: values.pop(key)
            for key in (
                "website_url",
                "country_code",
                "industry",
                "employee_min",
                "employee_max",
                "description",
            )
        }
        return _company_output(svc.attach_company(**values, shared_values=shared))

    @app.get(prefix + "/companies/{relationship_id}")
    def company(relationship_id: str, svc: CompanyService = Depends(company_service)):
        return _company_output(svc.get_company(relationship_id))

    @app.patch(prefix + "/companies/{relationship_id}")
    def update_company(
        relationship_id: str,
        body: CompanyRelationshipUpdate,
        svc: CompanyService = Depends(company_service),
    ):
        return _company_output(svc.update_relationship(relationship_id, **body.model_dump()))

    @app.get(prefix + "/companies/{relationship_id}/facts")
    def facts(relationship_id: str, svc: CompanyService = Depends(company_service)):
        return [_fact_output(item) for item in svc.list_facts(relationship_id)]

    @app.get(prefix + "/companies/{relationship_id}/intelligence")
    def intelligence(
        relationship_id: str, svc: IntelligenceService = Depends(intelligence_service)
    ):
        return svc.list(relationship_id)

    @app.get(prefix + "/companies/{relationship_id}/intelligence/{fact_key}")
    def intelligence_fact(
        relationship_id: str,
        fact_key: str,
        svc: IntelligenceService = Depends(intelligence_service),
    ):
        return svc.get(relationship_id, fact_key)

    @app.post(prefix + "/companies/{relationship_id}/intelligence/{fact_key}/review")
    def review_intelligence_fact(
        relationship_id: str,
        fact_key: str,
        body: IntelligenceReview,
        svc: IntelligenceService = Depends(intelligence_service),
    ):
        if body.action == "REVOKE":
            return svc.revoke(relationship_id, fact_key, body.note)
        try:
            action = ReviewAction(body.action)
        except ValueError:
            raise ValueError("unsupported review action") from None
        values = body.model_dump(exclude={"action"})
        return svc.review(relationship_id, fact_key, ReviewRequest(action=action, **values))

    @app.get(prefix + "/companies/{relationship_id}/fact-history/{fact_key}")
    def fact_history(
        relationship_id: str,
        fact_key: str,
        svc: IntelligenceService = Depends(intelligence_service),
    ):
        return [_fact_output(item) for item in svc.history(relationship_id, fact_key)]

    fit_prefix = prefix + "/companies/{relationship_id}/fit-assessments"

    @app.post(fit_prefix, status_code=201)
    def assess_fit(
        relationship_id: str,
        body: FitAssessmentRequest,
        svc: FitAssessmentService = Depends(fit_service),
    ):
        return _assessment_output(svc.evaluate(relationship_id, body.product_id, body.icp_id))

    @app.get(fit_prefix)
    def fit_history(relationship_id: str, svc: FitAssessmentService = Depends(fit_service)):
        return [_assessment_output(item) for item in svc.list(relationship_id)]

    @app.post(fit_prefix + "/evaluate-all-products", status_code=201)
    def assess_all_products(
        relationship_id: str,
        body: EvaluateAllProductsRequest,
        svc: FitAssessmentService = Depends(fit_service),
    ):
        return [
            _assessment_output(item) for item in svc.evaluate_all(relationship_id, body.product_id)
        ]

    @app.get(fit_prefix + "/{assessment_id}")
    def fit_assessment(
        relationship_id: str,
        assessment_id: str,
        svc: FitAssessmentService = Depends(fit_service),
    ):
        return _assessment_output(svc.get(relationship_id, assessment_id))

    @app.get(fit_prefix + "/{assessment_id}/freshness")
    def fit_assessment_freshness(
        relationship_id: str,
        assessment_id: str,
        svc: FitAssessmentFreshnessService = Depends(fit_freshness_service),
    ):
        return svc.get(relationship_id, assessment_id)

    @app.post(fit_prefix + "/{assessment_id}/reevaluate", status_code=201)
    def reevaluate_fit_assessment(
        relationship_id: str,
        assessment_id: str,
        svc: FitAssessmentService = Depends(fit_service),
        freshness: FitAssessmentFreshnessService = Depends(fit_freshness_service),
    ):
        old = svc.get(relationship_id, assessment_id)
        current = freshness.get(relationship_id, assessment_id)
        return _assessment_output(
            svc.evaluate(relationship_id, old.product_id, current["current_icp_id"])
        )

    qualification_prefix = prefix + "/companies/{relationship_id}/qualifications"

    @app.post(qualification_prefix, status_code=201)
    def qualify_lead(
        relationship_id: str,
        body: QualificationRequest,
        svc: LeadQualificationService = Depends(qualification_service),
    ):
        return _qualification_output(svc.execute(relationship_id, body.fit_assessment_id))

    @app.get(qualification_prefix)
    def qualification_history(
        relationship_id: str,
        svc: LeadQualificationService = Depends(qualification_service),
    ):
        return [_qualification_output(item) for item in svc.list(relationship_id)]

    @app.get(qualification_prefix + "/{qualification_id}")
    def qualification(
        relationship_id: str,
        qualification_id: str,
        svc: LeadQualificationService = Depends(qualification_service),
    ):
        return _qualification_output(svc.get(relationship_id, qualification_id))

    @app.post(qualification_prefix + "/{qualification_id}/reevaluate", status_code=201)
    def reevaluate_qualification(
        relationship_id: str,
        qualification_id: str,
        svc: LeadQualificationService = Depends(qualification_service),
    ):
        return _qualification_output(svc.reevaluate(relationship_id, qualification_id))

    contact_prefix = prefix + "/companies/{relationship_id}/contacts"

    @app.post(contact_prefix + "/discover", status_code=201)
    def discover_contacts(
        relationship_id: str,
        body: ContactDiscoveryRequest,
        svc: ContactDiscoveryService = Depends(contact_service),
    ):
        return [
            _contact_output(x)
            for x in svc.discover(
                relationship_id,
                body.qualification_id,
                body.provider,
                body.max_results,
                body.force_refresh,
            )
        ]

    @app.get(contact_prefix)
    def contacts(relationship_id: str, svc: ContactDiscoveryService = Depends(contact_service)):
        return [_contact_output(x) for x in svc.list(relationship_id)]

    @app.get(contact_prefix + "/{contact_id}")
    def contact(
        relationship_id: str,
        contact_id: str,
        svc: ContactDiscoveryService = Depends(contact_service),
    ):
        return _contact_output(svc.get(relationship_id, contact_id))

    @app.post(contact_prefix + "/{contact_id}/find-email")
    def find_contact_email(
        relationship_id: str,
        contact_id: str,
        body: ContactProviderRequest,
        svc: ContactDiscoveryService = Depends(contact_service),
    ):
        return _contact_output(
            svc.find_email(relationship_id, contact_id, body.provider, body.force_refresh)
        )

    @app.post(contact_prefix + "/{contact_id}/verify-email")
    def verify_contact_email(
        relationship_id: str,
        contact_id: str,
        body: VerifyEmailRequest,
        svc: ContactDiscoveryService = Depends(contact_service),
    ):
        return _contact_output(
            svc.verify_email(
                relationship_id, contact_id, body.email, body.provider, body.force_refresh
            )
        )

    @app.post(prefix + "/companies/{relationship_id}/facts", status_code=201)
    def add_fact(
        relationship_id: str,
        body: CompanyFactWrite,
        svc: CompanyService = Depends(company_service),
    ):
        payload = body.model_dump()
        payload["evidence"] = [EvidenceInput(**item) for item in payload["evidence"]]
        return _fact_output(svc.add_fact(relationship_id, FactInput(**payload)))

    @app.get(prefix + "/data-sources")
    def sources(svc: CompanyService = Depends(company_service)):
        return [_source_output(item) for item in svc.list_sources()]

    @app.post(prefix + "/data-sources", status_code=201)
    def create_source(body: DataSourceWrite, svc: CompanyService = Depends(company_service)):
        return _source_output(svc.get_or_create_source(**body.model_dump()))

    @app.post(prefix + "/company-imports/preview")
    def preview_import(body: CsvImport, svc: CompanyService = Depends(company_service)):
        return _report_output(svc.preview_csv(body.content))

    @app.post(prefix + "/company-imports", status_code=201)
    def execute_import(body: CsvImport, svc: CompanyService = Depends(company_service)):
        return _report_output(svc.import_csv(body.content))

    @app.post(prefix + "/companies/{relationship_id}/research", status_code=201)
    def research_company(
        relationship_id: str,
        body: ResearchRequest,
        svc: CompanyResearchService = Depends(research_service),
    ):
        return _run_output(svc.run(relationship_id, **body.model_dump()))

    @app.get(prefix + "/companies/{relationship_id}/research-runs")
    def research_runs(
        relationship_id: str, svc: CompanyResearchService = Depends(research_service)
    ):
        return [_run_output(run) for run in svc.list_runs(relationship_id)]

    @app.get(prefix + "/provider-usage")
    def provider_usage(svc: CompanyResearchService = Depends(research_service)):
        return svc.usage_report()

    @app.get(prefix + "/providers/status")
    def provider_status(
        context: TenantContext = Depends(tenant),
        db: Session = Depends(session),
    ):
        # Resolving tenant first intentionally protects even configuration metadata.
        # Each organization sees its own data access (its keys, or the platform's).
        registry = app.state.provider_registry
        resolve = getattr(registry, "for_organization", None)
        return (resolve(db, context.organization_id) if resolve else registry).status()

    register_campaign_routes(app, prefix, tenant, session)
    register_account_routes(app, prefix, tenant, session, current_user, secret)
    _register_web_routes(app, session)
    return app


def _register_web_routes(app: FastAPI, session_dependency) -> None:
    """Serve the single-page operator UI and the public unsubscribe pages."""

    if WEB_ROOT.is_dir():
        app.mount("/static", StaticFiles(directory=WEB_ROOT), name="static")

    brand = load_brand()

    def page(name: str):
        template = WEB_ROOT / name
        if not template.is_file():
            return JSONResponse({"detail": "Web interface is not installed"}, status_code=404)
        return HTMLResponse(render_template(template, brand))

    @app.get("/", include_in_schema=False)
    def home_page():
        """Public product homepage."""
        return page("home.html")

    @app.get("/app", include_in_schema=False)
    def web_app():
        """The signed-in application (single-page interface)."""
        return page("index.html")

    def account_page():
        """Request access, confirm email, reset password and join-a-team pages."""
        return page("account.html")

    for path in ("/signup", "/verify-email", "/forgot-password", "/reset-password", "/join"):
        app.add_api_route(path, account_page, include_in_schema=False, methods=["GET"])

    @app.get("/email-check", include_in_schema=False)
    def email_check_page():
        """Free public "Will your emails reach the inbox?" check (SPF, DKIM, DMARC, MX)."""
        return page("email-check.html")

    @app.get("/book/{slug}", include_in_schema=False)
    def booking_page(slug: str):
        """Public meeting booking page (times come from /api/v1/public/booking/{slug})."""
        return page("book.html")

    def recipient(token: str):
        links: UnsubscribeLinks | None = app.state.unsubscribe_links
        if links is None:
            return None
        try:
            return links.parse(token)
        except InvalidUnsubscribeToken:
            return None

    @app.get("/unsubscribe", include_in_schema=False)
    def unsubscribe_page(t: str = ""):
        found = recipient(t)
        if found is None:
            return _public_page(
                "Link not valid",
                "<p>This unsubscribe link is not valid. If you keep receiving emails you did "
                "not ask for, reply to the sender and ask to be removed.</p>",
                status_code=404,
            )
        action = "/unsubscribe?" + html.escape(f"t={t}", quote=True)
        return _public_page(
            "Unsubscribe",
            f"<p>Stop receiving emails at <strong>{html.escape(_mask_email(found.email))}"
            "</strong>?</p>"
            f'<form method="post" action="{action}">'
            '<button class="btn primary" type="submit">Unsubscribe</button></form>',
        )

    @app.post("/unsubscribe", include_in_schema=False)
    def unsubscribe(t: str = "", db: Session = Depends(session_dependency)):
        # Handles both the confirmation form and RFC 8058 one-click POSTs from mail clients.
        found = recipient(t)
        if found is None:
            return _public_page(
                "Link not valid",
                "<p>This unsubscribe link is not valid.</p>",
                status_code=404,
            )
        try:
            record_opt_out(db, found)
        except InvalidUnsubscribeToken:
            return _public_page(
                "Link not valid",
                "<p>This unsubscribe link is no longer valid.</p>",
                status_code=404,
            )
        return _public_page(
            "You are unsubscribed",
            f"<p><strong>{html.escape(_mask_email(found.email))}</strong> will not receive "
            "further emails from this sender.</p>",
        )


def _mask_email(email: str) -> str:
    local, _, domain = email.partition("@")
    visible = local[:2] if len(local) > 2 else local[:1]
    return f"{visible}{'*' * max(1, len(local) - len(visible))}@{domain}"


def _public_page(title: str, body_html: str, status_code: int = 200) -> HTMLResponse:
    page = (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)}</title>"
        "<link rel=\"stylesheet\" href=\"/static/app.css\">"
        "<link rel=\"icon\" href=\"/static/favicon.svg\" type=\"image/svg+xml\"></head>"
        "<body class=\"public\"><main class=\"public-card\">"
        f"<h1>{html.escape(title)}</h1>{body_html}</main></body></html>"
    )
    return HTMLResponse(page, status_code=status_code)


def _company_output(item) -> dict[str, Any]:
    domain = next(
        (value.normalized_value for value in item.company.identifiers if value.kind == "DOMAIN"),
        None,
    )
    return {
        "id": item.id,
        "organization_id": item.organization_id,
        "company_id": item.company_id,
        "company": {
            "id": item.company.id,
            "canonical_name": item.company.canonical_name,
        },
        "domain": domain,
        "canonical_name": item.company.canonical_name,
        "website_url": item.company.website_url,
        "country_code": item.company.country_code,
        "industry": item.company.industry,
        "employee_min": item.company.employee_min,
        "employee_max": item.company.employee_max,
        "description": item.company.description,
        "lifecycle_status": item.lifecycle_status,
        "private_notes": item.private_notes,
    }


def _fact_output(item) -> dict[str, Any]:
    return {
        "id": item.id,
        "company_id": item.company_id,
        "organization_id": item.organization_id,
        "fact_key": item.fact_key,
        "value": item.value,
        "classification": item.classification,
        "redistribution_status": item.redistribution_status,
        "confidence": item.confidence,
        "observed_at": item.observed_at,
        "valid_until": item.valid_until,
        "model_version": item.model_version,
        "research_run_id": item.research_run_id,
        "evidence": [
            {
                "id": evidence.id,
                "data_source_id": evidence.data_source_id,
                "reference_url": evidence.reference_url,
                "reference_text": evidence.reference_text,
                "retrieved_at": evidence.retrieved_at,
                "last_verified_at": evidence.last_verified_at,
            }
            for evidence in item.evidences
        ],
    }


def _source_output(source) -> dict[str, Any]:
    return {
        "id": source.id,
        "provider_key": source.provider_key,
        "display_name": source.display_name,
        "external_reference": source.external_reference,
        "is_active": source.is_active,
    }


def _report_output(report: ImportReport) -> dict[str, Any]:
    return {
        **{key: value for key, value in report.__dict__.items() if key != "rows"},
        "rows": [
            {key: value for key, value in row.__dict__.items() if key != "values"}
            for row in report.rows
        ],
    }


def _run_output(run) -> dict[str, Any]:
    return {
        "id": run.id,
        "organization_id": run.organization_id,
        "company_id": run.company_id,
        "initiated_by_user_id": run.initiated_by_user_id,
        "mode": run.mode,
        "status": run.status,
        "started_at": run.started_at,
        "completed_at": run.completed_at,
        "providers_attempted": run.providers_attempted,
        "providers_succeeded": run.providers_succeeded,
        "error_summary": run.error_summary,
        "workflow_version": run.workflow_version,
    }


def _assessment_output(item) -> dict[str, Any]:
    return {
        "id": item.id,
        "organization_id": item.organization_id,
        "company_id": item.company_id,
        "organization_company_id": item.organization_company_id,
        "product_id": item.product_id,
        "icp_id": item.icp_id,
        "icp_version": item.icp_version,
        "fit_score": item.score,
        "evidence_coverage": item.evidence_coverage,
        "confidence": item.confidence,
        "grade": item.grade,
        "status": item.status,
        "evaluated_at": item.evaluated_at,
        "workflow_version": item.workflow_version,
        "evidence_snapshot": item.evidence_snapshot,
        "explanation": item.explanation,
        "classification": item.classification,
        "created_by_user_id": item.created_by_user_id,
    }


def _qualification_output(item) -> dict[str, Any]:
    return {
        "qualification_id": item.id,
        "organization_id": item.organization_id,
        "company_id": item.company_id,
        "organization_company_id": item.organization_company_id,
        "product_id": item.product_id,
        "fit_assessment_id": item.fit_assessment_id,
        **item.reasons.get("fit_summary", {}),
        "qualification_score": item.qualification_score,
        "qualification_grade": item.qualification_grade,
        "status": item.status,
        "confidence": item.confidence,
        "recommended_buyer_role": item.recommended_buyer_role,
        "buyer_role_confidence": item.buyer_role_confidence,
        "alternative_buyer_roles": item.alternative_buyer_roles,
        "positive_reasons": item.reasons.get("positive_reasons", []),
        "negative_reasons": item.reasons.get("negative_reasons", []),
        "buyer_role_reason_codes": item.reasons.get("buyer_role_reason_codes", []),
        "research_gaps": item.research_gaps,
        "component_scores": item.component_scores,
        "workflow_version": item.workflow_version,
        "qualified_at": item.qualified_at,
        "classification": item.classification,
        "created_by_user_id": item.created_by_user_id,
    }


def _contact_output(item) -> dict[str, Any]:
    return {
        "id": item.id,
        "organization_id": item.organization_id,
        "organization_company_id": item.organization_company_id,
        "company_id": item.company_id,
        "qualification_id": item.qualification_id,
        "provider_key": item.provider_key,
        "first_name": item.first_name,
        "last_name": item.last_name,
        "full_name": item.full_name,
        "job_title": item.job_title,
        "department": item.department,
        "seniority": item.seniority,
        "normalized_buyer_role": item.normalized_buyer_role,
        "buyer_role_match": item.buyer_role_match,
        "buyer_role_match_reason": item.buyer_role_match_reason,
        "persona_name": item.persona_name,
        "review_status": item.review_status,
        "contact_status": item.contact_status,
        "employment_status": item.employment_status,
        "confidence": item.confidence,
        "discovered_at": item.discovered_at,
        "last_verified_at": item.last_verified_at,
        "classification": item.classification,
        "redistribution_status": item.redistribution_status,
        "emails": [
            {
                "id": x.id,
                "email": x.email,
                "email_type": x.email_type,
                "source_provider": x.source_provider,
                "verification_status": x.verification_status,
                "verification_score": x.verification_score,
                "found_at": x.found_at,
                "verified_at": x.verified_at,
                "classification": x.classification,
                "redistribution_status": x.redistribution_status,
            }
            for x in item.channels
        ],
    }
