from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from marketingiq.infrastructure.ai_config import (
    API_KEY_ENV,
    DEFAULT_TIMEOUTS,
    FEATURE_ENV,
    AIFeature,
    AIProviderName,
    resolve_ai_settings,
)

_TRUE_VALUES = {"1", "true", "yes", "on"}
_FALSE_VALUES = {"0", "false", "no", "off"}
_PRODUCTION_ENVIRONMENT = "production"
_BACKUP_STRATEGIES = {"operator_managed", "provider_managed"}


@dataclass(frozen=True)
class DeploymentConfigReport:
    errors: tuple[str, ...]
    integrations: Mapping[str, bool]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict[str, object]:
        return {
            "status": "ok" if self.ok else "invalid",
            "errors": list(self.errors),
            "integrations": dict(self.integrations),
        }


def validate_deployment_environment(
    env: Mapping[str, str] | None = None,
) -> DeploymentConfigReport:
    """Validate deployment configuration without opening network connections."""

    values = os.environ if env is None else env
    errors: list[str] = []

    app_environment = values.get("APP_ENV", "").strip().lower()
    if app_environment != _PRODUCTION_ENVIRONMENT:
        errors.append("APP_ENV must be production for deployment preflight")

    database_url = values.get("DATABASE_URL", "").strip()
    if not database_url:
        errors.append("DATABASE_URL is required")
    else:
        try:
            parsed_url = make_url(database_url)
        except ArgumentError:
            errors.append("DATABASE_URL is invalid")
        else:
            if parsed_url.drivername != "mysql+pymysql":
                errors.append("DATABASE_URL must use mysql+pymysql for shared-hosting deployment")
            if parsed_url.password == "change-me":
                errors.append("DATABASE_URL must not use the example database password")

    auth_secret = values.get("AUTH_SECRET", "")
    if len(auth_secret) < 32:
        errors.append("AUTH_SECRET must contain at least 32 characters")
    elif auth_secret == "replace-with-a-random-development-value":
        errors.append("AUTH_SECRET must not use the example development value")

    backup_strategy = values.get("DATABASE_BACKUP_STRATEGY", "").strip().lower()
    if backup_strategy not in _BACKUP_STRATEGIES:
        errors.append(
            "DATABASE_BACKUP_STRATEGY must be provider_managed or operator_managed"
        )

    retention_raw = values.get("DATABASE_BACKUP_RETENTION_DAYS", "").strip()
    if not retention_raw:
        errors.append("DATABASE_BACKUP_RETENTION_DAYS is required")
    else:
        _validate_int(
            values,
            errors,
            "DATABASE_BACKUP_RETENTION_DAYS",
            default=retention_raw,
            minimum=1,
            maximum=3650,
        )

    restore_test_raw = values.get("DATABASE_RESTORE_TEST_DATE", "").strip()
    if not restore_test_raw:
        errors.append("DATABASE_RESTORE_TEST_DATE is required")
    else:
        try:
            restore_test_date = date.fromisoformat(restore_test_raw)
        except ValueError:
            errors.append("DATABASE_RESTORE_TEST_DATE must use YYYY-MM-DD")
        else:
            if restore_test_date > date.today():
                errors.append("DATABASE_RESTORE_TEST_DATE must not be in the future")

    _validate_int(
        values,
        errors,
        "DB_POOL_RECYCLE_SECONDS",
        default="280",
        minimum=1,
    )
    _validate_int(
        values,
        errors,
        "AUTOMATION_CRON_BATCH_SIZE",
        default="20",
        minimum=1,
        maximum=100,
    )
    _validate_int(
        values,
        errors,
        "PIPELINE_SYNC_BATCH_SIZE",
        default="100",
        minimum=1,
        maximum=500,
    )
    _validate_int(
        values,
        errors,
        "MAILBOX_ENGAGEMENT_BATCH_SIZE",
        default="100",
        minimum=1,
        maximum=1000,
    )

    smtp_enabled = _any_value(
        values,
        "SMTP_HOST",
        "SMTP_USERNAME",
        "SMTP_PASSWORD",
        "SMTP_FROM_EMAIL",
    )
    if smtp_enabled:
        _require(values, errors, "SMTP_HOST")
        _require(values, errors, "SMTP_FROM_EMAIL")
        _validate_paired(values, errors, "SMTP_USERNAME", "SMTP_PASSWORD")
        _validate_int(
            values,
            errors,
            "SMTP_PORT",
            default="587",
            minimum=1,
            maximum=65535,
        )
        smtp_ssl = _validate_bool(values, errors, "SMTP_USE_SSL", default=False)
        smtp_starttls = _validate_bool(values, errors, "SMTP_STARTTLS", default=True)
        if smtp_ssl is True and smtp_starttls is True:
            errors.append("SMTP_USE_SSL and SMTP_STARTTLS cannot both be true")
        public_url = values.get("MARKETINGIQ_PUBLIC_URL", "").strip()
        if not public_url:
            errors.append(
                "MARKETINGIQ_PUBLIC_URL is required when SMTP is enabled "
                "so outbound email can carry an unsubscribe link"
            )
        elif not public_url.startswith("https://") or len(public_url) <= len("https://"):
            errors.append("MARKETINGIQ_PUBLIC_URL must be an absolute https:// URL")

    imap_enabled = _any_value(values, "IMAP_HOST", "IMAP_USERNAME", "IMAP_PASSWORD")
    if imap_enabled:
        _require(values, errors, "IMAP_HOST")
        _require(values, errors, "IMAP_USERNAME")
        _require(values, errors, "IMAP_PASSWORD")
        _require(values, errors, "IMAP_MAILBOX", default="INBOX")
        _validate_int(
            values,
            errors,
            "IMAP_PORT",
            default="993",
            minimum=1,
            maximum=65535,
        )
        imap_ssl = _validate_bool(values, errors, "IMAP_USE_SSL", default=True)
        imap_starttls = _validate_bool(values, errors, "IMAP_STARTTLS", default=False)
        if imap_ssl is True and imap_starttls is True:
            errors.append("IMAP_USE_SSL and IMAP_STARTTLS cannot both be true")

    ai_enabled = {feature: _validate_ai_feature(values, errors, feature) for feature in AIFeature}

    webhook_enabled = bool(values.get("ENGAGEMENT_WEBHOOK_SECRET", "").strip())
    if webhook_enabled:
        if len(values.get("ENGAGEMENT_WEBHOOK_SECRET", "").strip()) < 32:
            errors.append("ENGAGEMENT_WEBHOOK_SECRET must contain at least 32 characters")
        _validate_int(
            values,
            errors,
            "ENGAGEMENT_WEBHOOK_MAX_AGE_SECONDS",
            default="300",
            minimum=30,
            maximum=3600,
        )

    integrations = {
        "smtp": smtp_enabled,
        "imap": imap_enabled,
        "openai": bool(values.get("OPENAI_API_KEY", "").strip()),
        "anthropic": bool(values.get("ANTHROPIC_API_KEY", "").strip()),
        "deepseek": bool(values.get("DEEPSEEK_API_KEY", "").strip()),
        "campaign_ai": ai_enabled[AIFeature.CAMPAIGN],
        "ai_company_discovery": ai_enabled[AIFeature.DISCOVERY],
        "decision_maker_ai": ai_enabled[AIFeature.DECISION_MAKER],
        "hunter": bool(values.get("HUNTER_API_KEY", "").strip()),
        "reoon": bool(values.get("REOON_API_KEY", "").strip()),
        "zerobounce": bool(values.get("ZEROBOUNCE_API_KEY", "").strip()),
        "engagement_webhook": webhook_enabled,
    }
    return DeploymentConfigReport(tuple(dict.fromkeys(errors)), integrations)


def _validate_ai_feature(env: Mapping[str, str], errors: list[str], feature: AIFeature) -> bool:
    """Validate one AI feature's provider selection; returns whether the feature is usable."""

    settings = resolve_ai_settings(feature, env)
    if settings.error or settings.provider is None:
        errors.append(settings.error or f"{feature.value} AI provider is invalid")
        return False
    explicitly_selected = _any_value(env, *FEATURE_ENV[feature].provider)
    key_name = API_KEY_ENV[settings.provider]
    if explicitly_selected and not settings.api_key:
        errors.append(
            f"{key_name} is required because AI provider {settings.provider.value} is selected"
        )
    if settings.api_key:
        _validate_float(
            env,
            errors,
            FEATURE_ENV[feature].timeout,
            default=f"{DEFAULT_TIMEOUTS[feature]:g}",
            minimum_exclusive=0,
        )
    base_url = env.get("DEEPSEEK_BASE_URL", "").strip()
    if settings.provider == AIProviderName.DEEPSEEK and base_url and not base_url.startswith(
        "https://"
    ):
        errors.append("DEEPSEEK_BASE_URL must use https")
    return settings.configured


def _any_value(env: Mapping[str, str], *names: str) -> bool:
    return any(bool(env.get(name, "").strip()) for name in names)


def _require(
    env: Mapping[str, str],
    errors: list[str],
    name: str,
    *,
    default: str | None = None,
) -> None:
    value = env.get(name, default or "").strip()
    if not value:
        errors.append(f"{name} is required when its integration is enabled")


def _validate_paired(
    env: Mapping[str, str],
    errors: list[str],
    first: str,
    second: str,
) -> None:
    first_set = bool(env.get(first, "").strip())
    second_set = bool(env.get(second, "").strip())
    if first_set != second_set:
        errors.append(f"{first} and {second} must be configured together")


def _validate_bool(
    env: Mapping[str, str],
    errors: list[str],
    name: str,
    *,
    default: bool,
) -> bool | None:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    normalized = raw.strip().lower()
    if normalized in _TRUE_VALUES:
        return True
    if normalized in _FALSE_VALUES:
        return False
    errors.append(f"{name} must be a boolean value")
    return None


def _validate_int(
    env: Mapping[str, str],
    errors: list[str],
    name: str,
    *,
    default: str,
    minimum: int,
    maximum: int | None = None,
) -> int | None:
    raw = env.get(name, default).strip()
    try:
        value = int(raw)
    except ValueError:
        errors.append(f"{name} must be an integer")
        return None
    if value < minimum or (maximum is not None and value > maximum):
        if maximum is None:
            errors.append(f"{name} must be at least {minimum}")
        else:
            errors.append(f"{name} must be between {minimum} and {maximum}")
        return None
    return value


def _validate_float(
    env: Mapping[str, str],
    errors: list[str],
    name: str,
    *,
    default: str,
    minimum_exclusive: float,
) -> float | None:
    raw = env.get(name, default).strip()
    try:
        value = float(raw)
    except ValueError:
        errors.append(f"{name} must be a number")
        return None
    if value <= minimum_exclusive:
        errors.append(f"{name} must be greater than {minimum_exclusive:g}")
        return None
    return value
