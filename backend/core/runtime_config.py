"""Fail before serving traffic when the production SaaS configuration is unsafe."""
import re


def production_errors(env):
    if str(env.get("SAAS_MODE", "")).lower() not in {"true", "1", "yes", "on"}:
        return []
    if env.get("APP_ENV", "development").lower() != "production":
        return []
    errors = []
    if len(env.get("SECRET_KEY", "")) < 32 or "REPLACE_" in env.get("SECRET_KEY", ""):
        errors.append("SECRET_KEY must contain at least 32 characters")
    domain = env.get("SAAS_BASE_DOMAIN", "")
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\.[a-z]{2,}", domain) or domain.endswith(".localhost"):
        errors.append("SAAS_BASE_DOMAIN must be a public hostname")
    if env.get("SAAS_URL_SCHEME") != "https" or env.get("SAAS_URL_PORT"):
        errors.append("Production company URLs must use HTTPS without a custom port")
    if not env.get("MONGO_URL", "").startswith(("mongodb://", "mongodb+srv://")):
        errors.append("MONGO_URL must be configured")
    platform = env.get("PLATFORM_DB_NAME", "")
    if not platform or platform == env.get("DB_NAME"):
        errors.append("PLATFORM_DB_NAME must be separate from the legacy DB_NAME")
    if env.get("MAIL_OUTBOX_DIR"):
        errors.append("MAIL_OUTBOX_DIR is for local development only")
    if env.get("DEMO_MODE", "false").lower() in {"true", "1", "yes", "on"}:
        errors.append("DEMO_MODE must be disabled in production")
    if not env.get("RESEND_API_KEY"):
        errors.append("RESEND_API_KEY is required for signup and password recovery")
    sender = env.get("SENDER_EMAIL", "")
    if "@" not in sender or "resend.dev" in sender.lower():
        errors.append("SENDER_EMAIL must use your verified sending domain")
    provider = env.get("PAYMENT_PROVIDER", "").lower()
    if provider not in {"", "razorpay"}:
        errors.append("PAYMENT_PROVIDER must be razorpay or empty (offline renewal)")
    if provider == "razorpay":
        for key in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"):
            if not env.get(key):
                errors.append(f"{key} is required for Razorpay")
        key_id = env.get("RAZORPAY_KEY_ID", "")
        if not key_id.startswith(("rzp_test_", "rzp_live_")):
            errors.append("RAZORPAY_KEY_ID must be a Razorpay test or live key")
        if key_id.startswith("rzp_live_") and env.get("ALLOW_LIVE_PAYMENTS", "").lower() != "true":
            errors.append("Live Razorpay keys require ALLOW_LIVE_PAYMENTS=true")
    if not env.get("LOCAL_UPLOAD_DIR", "").startswith("/"):
        errors.append("LOCAL_UPLOAD_DIR must be an absolute persistent directory")
    return errors


def validate_production(env):
    errors = production_errors(env)
    if errors:
        raise RuntimeError("Production configuration errors:\n- " + "\n- ".join(errors))
