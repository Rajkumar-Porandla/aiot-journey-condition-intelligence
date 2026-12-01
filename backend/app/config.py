"""Application configuration.

All secrets and environment-specific values are read from environment
variables (optionally loaded from ``backend/.env``). Nothing secret is
hard-coded in source control.
"""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
IS_VERCEL = bool(os.environ.get("VERCEL"))
INSTANCE_DIR = Path("/tmp/aiot_instance") if IS_VERCEL else (BACKEND_DIR / "instance")
ML_DIR = BACKEND_DIR / "ml"

load_dotenv(BACKEND_DIR / ".env")


def _load_or_create_secret_key() -> str:
    """Return SECRET_KEY from the environment, or a locally persisted random key.

    For a local student project it is convenient not to require manual setup,
    but the key must never live in source code. If ``SECRET_KEY`` is not set we
    generate a random key once and store it in ``INSTANCE_DIR/.secret_key``
    (falling back to ``/tmp`` or an in-memory key on read-only filesystems such
    as serverless runtimes).
    """
    env_key = os.environ.get("SECRET_KEY")
    if env_key:
        return env_key
    for candidate_dir in (INSTANCE_DIR, Path("/tmp/aiot_instance")):
        try:
            candidate_dir.mkdir(parents=True, exist_ok=True)
            key_file = candidate_dir / ".secret_key"
            if key_file.exists():
                existing = key_file.read_text().strip()
                if existing:
                    return existing
            key = secrets.token_hex(32)
            key_file.write_text(key)
            try:
                key_file.chmod(0o600)
            except OSError:
                pass
            return key
        except OSError:
            continue
    return secrets.token_hex(32)


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _default_db_uri() -> str:
    env_url = os.environ.get("DATABASE_URL")
    if env_url:
        return env_url
    for candidate_dir in (INSTANCE_DIR, Path("/tmp/aiot_instance")):
        try:
            candidate_dir.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{candidate_dir / 'aiot_journey.db'}"
        except OSError:
            continue
    return "sqlite:////tmp/aiot_journey.db"


class Config:
    SECRET_KEY = _load_or_create_secret_key()
    SQLALCHEMY_DATABASE_URI = _default_db_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {"connect_args": {"timeout": 30}}

    # Authentication token lifetime (hours)
    TOKEN_MAX_AGE_HOURS = _int_env("TOKEN_MAX_AGE_HOURS", 12)

    # CORS (only needed when the frontend is not served through the Vite proxy)
    CORS_ORIGINS = [
        o.strip()
        for o in os.environ.get(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if o.strip()
    ]

    # Sensor simulator defaults (can be overridden per journey)
    SIM_DEFAULT_INTERVAL_SECONDS = _int_env("SIM_DEFAULT_INTERVAL_SECONDS", 2)
    SIM_DEFAULT_STEP_MINUTES = _int_env("SIM_DEFAULT_STEP_MINUTES", 15)
    SIM_PREDICT_EVERY_N_READINGS = _int_env("SIM_PREDICT_EVERY_N_READINGS", 12)
    # Start the background simulator thread with the app (disabled in tests / serverless)
    SIM_ENGINE_ENABLED = os.environ.get("SIM_ENGINE_ENABLED", "0" if IS_VERCEL else "1") == "1"
    # On serverless runtimes without a background thread, advance In Transit shipments on telemetry polls
    SIM_ON_DEMAND_STEP = os.environ.get("SIM_ON_DEMAND_STEP", "1" if IS_VERCEL else "0") == "1"

    MODEL_DIR = Path(os.environ.get("MODEL_DIR", str(ML_DIR / "models")))
    CASES_DIR = Path(os.environ.get("CASES_DIR", str(INSTANCE_DIR / "cases")))
    MAX_CONTENT_LENGTH = 12 * 1024 * 1024  # 12 MB safety ceiling for CSV uploads

    TESTING = False


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SIM_ENGINE_ENABLED = False
    SIM_ON_DEMAND_STEP = False

