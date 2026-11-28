from marketingiq.infrastructure.deployment_config import validate_deployment_environment


def _valid_env() -> dict[str, str]:
    return {
        "APP_ENV": "production",
        "DATABASE_URL": "mysql+pymysql://marketingiq:secret@db.example/marketingiq?charset=utf8mb4",
        "AUTH_SECRET": "a-secure-production-secret-that-is-long-enough",
        "DATABASE_BACKUP_STRATEGY": "provider_managed",
        "DATABASE_BACKUP_RETENTION_DAYS": "7",
        "DATABASE_RESTORE_TEST_DATE": "2026-09-01",
    }


def test_minimal_shared_hosting_config_is_valid():
    report = validate_deployment_environment(_valid_env())

    assert report.ok is True
    assert report.errors == ()
    assert report.integrations == {
        "smtp": False,
        "imap": False,
        "openai": False,
        "anthropic": False,
        "deepseek": False,
        "campaign_ai": False,
        "ai_company_discovery": False,
        "decision_maker_ai": False,
        "hunter": False,
        "reoon": False,
        "zerobounce": False,
        "engagement_webhook": False,
    }


def test_core_database_and_batch_settings_are_validated():
    env = {
        **_valid_env(),
        "DATABASE_URL": "sqlite+pysqlite:///marketingiq.db",
        "AUTH_SECRET": "short",
        "DB_POOL_RECYCLE_SECONDS": "0",
        "AUTOMATION_CRON_BATCH_SIZE": "101",
        "PIPELINE_SYNC_BATCH_SIZE": "invalid",
        "MAILBOX_ENGAGEMENT_BATCH_SIZE": "1001",
    }

    report = validate_deployment_environment(env)

    assert report.ok is False
    assert "DATABASE_URL must use mysql+pymysql for shared-hosting deployment" in report.errors
    assert "AUTH_SECRET must contain at least 32 characters" in report.errors
    assert "DB_POOL_RECYCLE_SECONDS must be at least 1" in report.errors
    assert "AUTOMATION_CRON_BATCH_SIZE must be between 1 and 100" in report.errors
    assert "PIPELINE_SYNC_BATCH_SIZE must be an integer" in report.errors
    assert "MAILBOX_ENGAGEMENT_BATCH_SIZE must be between 1 and 1000" in report.errors


def test_partial_smtp_configuration_is_rejected():
    env = {
        **_valid_env(),
        "SMTP_HOST": "mail.example.com",
        "SMTP_FROM_EMAIL": "marketing@example.com",
        "SMTP_USERNAME": "marketing@example.com",
        "SMTP_USE_SSL": "true",
        "SMTP_STARTTLS": "true",
    }

    report = validate_deployment_environment(env)

    assert report.integrations["smtp"] is True
    assert "SMTP_USERNAME and SMTP_PASSWORD must be configured together" in report.errors
    assert "SMTP_USE_SSL and SMTP_STARTTLS cannot both be true" in report.errors


def test_partial_imap_and_invalid_boolean_configuration_are_rejected():
    env = {
        **_valid_env(),
        "IMAP_HOST": "mail.example.com",
        "IMAP_USERNAME": "marketing@example.com",
        "IMAP_USE_SSL": "sometimes",
        "IMAP_PORT": "70000",
    }

    report = validate_deployment_environment(env)

    assert report.integrations["imap"] is True
    assert "IMAP_PASSWORD is required when its integration is enabled" in report.errors
    assert "IMAP_USE_SSL must be a boolean value" in report.errors
    assert "IMAP_PORT must be between 1 and 65535" in report.errors


def test_optional_integrations_are_reported_without_exposing_secret_values():
    env = {
        **_valid_env(),
        "OPENAI_API_KEY": "openai-secret-value",
        "CAMPAIGN_AI_MODEL": "gpt-5.6-luna",
        "CAMPAIGN_AI_TIMEOUT_SECONDS": "30",
        "HUNTER_API_KEY": "hunter-secret-value",
        "ENGAGEMENT_WEBHOOK_SECRET": "webhook-secret-that-is-at-least-32-characters",
        "ENGAGEMENT_WEBHOOK_MAX_AGE_SECONDS": "300",
    }

    report = validate_deployment_environment(env)
    rendered = str(report.as_dict())

    assert report.ok is True
    assert report.integrations["openai"] is True
    assert report.integrations["hunter"] is True
    assert report.integrations["engagement_webhook"] is True
    assert "openai-secret-value" not in rendered
    assert "hunter-secret-value" not in rendered
    assert "webhook-secret-that-is-at-least-32-characters" not in rendered


def test_example_credentials_are_rejected():
    env = {
        "DATABASE_URL": (
            "mysql+pymysql://marketingiq:change-me@db.example/marketingiq?charset=utf8mb4"
        ),
        "AUTH_SECRET": "replace-with-a-random-development-value",
    }

    report = validate_deployment_environment(env)

    assert "DATABASE_URL must not use the example database password" in report.errors
    assert "AUTH_SECRET must not use the example development value" in report.errors


def test_deployment_preflight_requires_production_environment():
    env = {
        **_valid_env(),
        "APP_ENV": "staging",
    }

    report = validate_deployment_environment(env)

    assert report.ok is False
    assert "APP_ENV must be production for deployment preflight" in report.errors


def test_database_recovery_readiness_is_required():
    env = {
        **_valid_env(),
        "DATABASE_BACKUP_STRATEGY": "",
        "DATABASE_BACKUP_RETENTION_DAYS": "",
        "DATABASE_RESTORE_TEST_DATE": "",
    }

    report = validate_deployment_environment(env)

    assert report.ok is False
    assert (
        "DATABASE_BACKUP_STRATEGY must be provider_managed or operator_managed"
        in report.errors
    )
    assert "DATABASE_BACKUP_RETENTION_DAYS is required" in report.errors
    assert "DATABASE_RESTORE_TEST_DATE is required" in report.errors


def test_database_recovery_readiness_values_are_validated():
    env = {
        **_valid_env(),
        "DATABASE_BACKUP_STRATEGY": "unknown",
        "DATABASE_BACKUP_RETENTION_DAYS": "0",
        "DATABASE_RESTORE_TEST_DATE": "2999-01-01",
    }

    report = validate_deployment_environment(env)

    assert report.ok is False
    assert (
        "DATABASE_BACKUP_STRATEGY must be provider_managed or operator_managed"
        in report.errors
    )
    assert "DATABASE_BACKUP_RETENTION_DAYS must be between 1 and 3650" in report.errors
    assert "DATABASE_RESTORE_TEST_DATE must not be in the future" in report.errors


def test_database_restore_test_date_must_use_iso_date():
    env = {
        **_valid_env(),
        "DATABASE_RESTORE_TEST_DATE": "01/09/2026",
    }

    report = validate_deployment_environment(env)

    assert report.ok is False
    assert "DATABASE_RESTORE_TEST_DATE must use YYYY-MM-DD" in report.errors


def test_smtp_requires_https_public_url_for_unsubscribe_links():
    smtp = {
        **_valid_env(),
        "SMTP_HOST": "mail.example.com",
        "SMTP_FROM_EMAIL": "marketing@example.com",
    }

    missing = validate_deployment_environment(smtp)
    insecure = validate_deployment_environment(
        {**smtp, "MARKETINGIQ_PUBLIC_URL": "http://marketingiq.example.com"}
    )
    valid = validate_deployment_environment(
        {**smtp, "MARKETINGIQ_PUBLIC_URL": "https://marketingiq.example.com"}
    )

    assert any("MARKETINGIQ_PUBLIC_URL is required" in error for error in missing.errors)
    assert "MARKETINGIQ_PUBLIC_URL must be an absolute https:// URL" in insecure.errors
    assert valid.ok is True
    assert valid.integrations["smtp"] is True


def test_ai_provider_selection_is_validated():
    switched = {**_valid_env(), "AI_PROVIDER": "deepseek", "DEEPSEEK_API_KEY": "ds-secret"}
    report = validate_deployment_environment(switched)
    assert report.ok is True
    assert report.integrations["campaign_ai"] is True
    assert report.integrations["ai_company_discovery"] is True
    assert report.integrations["decision_maker_ai"] is True
    assert "ds-secret" not in str(report.as_dict())

    report = validate_deployment_environment({**_valid_env(), "AI_PROVIDER": "anthropic"})
    assert report.errors == (
        "ANTHROPIC_API_KEY is required because AI provider anthropic is selected",
    )

    stale_model = {
        **_valid_env(),
        "AI_PROVIDER": "anthropic",
        "ANTHROPIC_API_KEY": "key",
        "CAMPAIGN_AI_MODEL": "gpt-5.6-luna",
    }
    report = validate_deployment_environment(stale_model)
    assert any("CAMPAIGN_AI_MODEL 'gpt-5.6-luna'" in error for error in report.errors)
    assert report.integrations["campaign_ai"] is False
    assert report.integrations["ai_company_discovery"] is True
    # The decision-maker resolver ignores an inherited model from another vendor.
    assert report.integrations["decision_maker_ai"] is True

    report = validate_deployment_environment({**_valid_env(), "DISCOVERY_AI_PROVIDER": "gemini"})
    assert any("Unsupported AI provider 'gemini'" in error for error in report.errors)

    mixed = {
        **_valid_env(),
        "OPENAI_API_KEY": "o-key",
        "DISCOVERY_AI_PROVIDER": "deepseek",
        "DEEPSEEK_API_KEY": "d-key",
        "DEEPSEEK_BASE_URL": "http://insecure.example",
    }
    assert validate_deployment_environment(mixed).errors == ("DEEPSEEK_BASE_URL must use https",)
