import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from app.core.config import Settings

BASE = {"database_url": "postgresql+asyncpg://u:p@h/d", "jwt_secret_key": "x" * 40}
GOOD = {
    **BASE, "environment": "production", "storage_backend": "s3",
    "object_storage_access_key": "ak", "object_storage_secret_key": "sk",
    "cors_origins": ["https://aera.example.com"], "app_base_url": "https://aera.example.com",
    "mfa_encryption_key": Fernet.generate_key().decode(),
}  # fmt: skip


def test_valid_production_config_is_accepted():
    assert Settings(**GOOD).environment == "production"


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"storage_backend": "local"}, "STORAGE_BACKEND"),
        ({"object_storage_secret_key": None}, "OBJECT_STORAGE_ACCESS_KEY"),
        ({"cors_origins": ["http://localhost:3000"]}, "not localhost"),
        ({"cors_origins": ["http://app.example.com"]}, "https"),
        ({"rate_limit_enabled": False}, "RATE_LIMIT_ENABLED"),
        ({"mfa_encryption_key": None}, "MFA_ENCRYPTION_KEY is required"),
    ],
)
def test_misconfigured_production_fails_at_startup(override, message):
    with pytest.raises(ValidationError, match=message):
        Settings(**{**GOOD, **override})


def test_a_malformed_mfa_key_is_rejected_in_any_environment():
    with pytest.raises(ValidationError, match="Fernet key"):
        Settings(**{**BASE, "mfa_encryption_key": "not-a-valid-key"})


def test_development_defaults_stay_permissive():
    assert Settings(**BASE).storage_backend == "local"


async def test_health_and_ready(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    resp = await client.get("/ready")
    assert resp.status_code == 200 and resp.json() == {"status": "ready"}


async def test_ready_reports_503_without_leaking_details(client, monkeypatch):
    import app.core.database as db

    class Broken:
        async def __aenter__(self):
            raise ConnectionError("password=hunter2 host=internal-db")

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(db, "SessionFactory", lambda: Broken())
    resp = await client.get("/ready")
    assert resp.status_code == 503 and resp.json() == {"status": "unavailable"}
    assert "hunter2" not in resp.text


@pytest.mark.parametrize(
    ("override", "message"),
    [
        ({"email_backend": "log"}, "EMAIL_BACKEND=log"),
        ({"email_backend": "resend"}, "RESEND_API_KEY"),
        ({"app_base_url": "http://aera.example.com"}, "APP_BASE_URL"),
    ],
)
def test_email_settings_are_validated_in_production(override, message):
    with pytest.raises(ValidationError, match=message):
        Settings(**{**GOOD, **override})


def test_resend_production_config_is_accepted():
    cfg = Settings(**{**GOOD, "email_backend": "resend", "resend_api_key": "re_x", "email_from": "A <a@x.com>"})
    assert cfg.email_backend == "resend"
