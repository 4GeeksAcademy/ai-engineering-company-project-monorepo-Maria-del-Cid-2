import pytest

from app.rfp.database import get_rfp_database_url


def test_rfp_database_url_prefers_rfp_specific_setting(monkeypatch):
    monkeypatch.setenv("RFP_DATABASE_URL", "postgresql://rfp.example/nexova")
    monkeypatch.setenv("TELEMETRY_DATABASE_URL", "postgresql://telemetry.example/nexova")

    assert get_rfp_database_url() == "postgresql://rfp.example/nexova"


def test_rfp_database_url_uses_authorized_telemetry_fallback(monkeypatch):
    monkeypatch.delenv("RFP_DATABASE_URL", raising=False)
    monkeypatch.setenv("TELEMETRY_DATABASE_URL", "postgresql://telemetry.example/nexova")

    assert get_rfp_database_url() == "postgresql://telemetry.example/nexova"


def test_rfp_database_url_rejects_missing_or_unsupported_database(monkeypatch):
    monkeypatch.delenv("RFP_DATABASE_URL", raising=False)
    monkeypatch.delenv("TELEMETRY_DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="RFP_DATABASE_URL or TELEMETRY_DATABASE_URL"):
        get_rfp_database_url()

    monkeypatch.setenv("RFP_DATABASE_URL", "mysql://example/nexova")
    with pytest.raises(RuntimeError, match="must use PostgreSQL"):
        get_rfp_database_url()
