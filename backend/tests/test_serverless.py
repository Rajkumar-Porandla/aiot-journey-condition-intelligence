"""Tests for serverless (Vercel) compatibility: read-only FS fallback & on-demand stepping."""
import importlib
from pathlib import Path

from app import config as app_config
from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.models import Shipment
from app.services.seed import seed_database


def test_secret_key_survives_read_only_instance_dir(monkeypatch, tmp_path):
    """Config must never crash with OSError when INSTANCE_DIR is read-only."""
    monkeypatch.delenv("SECRET_KEY", raising=False)
    ro_path = Path("/nonexistent-readonly-root/instance")
    monkeypatch.setattr(app_config, "INSTANCE_DIR", ro_path)

    key = app_config._load_or_create_secret_key()
    assert isinstance(key, str) and len(key) >= 32


def test_default_db_uri_survives_read_only_instance_dir(monkeypatch):
    """Default SQLite URI must fall back to /tmp if INSTANCE_DIR is unwritable."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(app_config, "INSTANCE_DIR", Path("/nonexistent-readonly-root/instance"))

    uri = app_config._default_db_uri()
    assert uri.startswith("sqlite:////tmp/")


def test_serverless_on_demand_step_advances_in_transit_shipment():
    """When SIM_ON_DEMAND_STEP is enabled and engine thread is off, polling readings steps the journey."""

    class ServerlessTestConfig(TestConfig):
        SIM_ON_DEMAND_STEP = True

    app = create_app(config_class=ServerlessTestConfig, start_engine=False)
    with app.app_context():
        db.create_all()
        seed_database()
        in_transit = Shipment.query.filter_by(status="In Transit").first()
        assert in_transit is not None
        before_count = in_transit.readings.count()
        shipment_id = in_transit.id

        with app.test_client() as client:
            res = client.get(f"/api/readings/{shipment_id}")
            assert res.status_code == 200
            data = res.get_json()
            assert data["total_readings"] == before_count + 1

        db.session.remove()
        db.drop_all()
