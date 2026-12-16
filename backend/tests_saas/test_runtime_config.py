import pytest

from core.runtime_config import production_errors, validate_production


def config():
    return {
        "SAAS_MODE": "true", "APP_ENV": "production", "SECRET_KEY": "x" * 48,
        "SAAS_BASE_DOMAIN": "construction.drawlead.com", "SAAS_URL_SCHEME": "https",
        "MONGO_URL": "mongodb://127.0.0.1:27017", "PLATFORM_DB_NAME": "drawlead_platform",
        "DB_NAME": "legacy", "RESEND_API_KEY": "test-key", "SENDER_EMAIL": "HR <hr@example.com>",
        "LOCAL_UPLOAD_DIR": "/var/lib/drawlead-saas/uploads",
    }


def test_production_can_run_with_offline_renewal():
    assert production_errors(config()) == []


@pytest.mark.parametrize("field,value", [
    ("SECRET_KEY", "short"), ("SAAS_BASE_DOMAIN", "localhost"),
    ("SAAS_URL_SCHEME", "http"), ("SAAS_URL_PORT", "8001"),
    ("MONGO_URL", ""), ("PLATFORM_DB_NAME", "legacy"),
    ("MAIL_OUTBOX_DIR", "/tmp/mail"), ("RESEND_API_KEY", ""),
    ("SENDER_EMAIL", "onboarding@resend.dev"), ("PAYMENT_PROVIDER", "fake"),
    ("LOCAL_UPLOAD_DIR", "./uploads"),
    ("DEMO_MODE", "true"), ("SECRET_KEY", "REPLACE_WITH_A_RANDOM_SECRET_OF_AT_LEAST_32_CHARACTERS"),
])
def test_production_refuses_development_settings(field, value):
    with pytest.raises(RuntimeError):
        validate_production({**config(), field: value})


def test_razorpay_requires_complete_keys_and_explicit_live_switch():
    env = {**config(), "PAYMENT_PROVIDER": "razorpay", "RAZORPAY_KEY_ID": "rzp_live_test"}
    assert production_errors(env)
    env.update(RAZORPAY_KEY_SECRET="test", RAZORPAY_WEBHOOK_SECRET="test", ALLOW_LIVE_PAYMENTS="true")
    assert not production_errors(env)


def test_local_and_legacy_modes_are_unchanged():
    assert not production_errors({"SAAS_MODE": "true", "APP_ENV": "development"})
    assert not production_errors({"SAAS_MODE": "false", "APP_ENV": "production"})
