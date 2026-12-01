"""Comprehensive tests for Default & Custom Dataset Cases, Dynamic RF Training, XAI, and Batch CSV."""
import io
import math
import random

import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.services.seed import seed_database


def _make_custom_csv(n_rows=120, include_formula=False):
    rng = random.Random(7)
    lines = ["batch_id,zone,ambient_temp,vibration,transit_hours,quality_score,quality_grade"]
    zones = ["North", "South", "Coastal"]
    for i in range(n_rows):
        batch = f"B{i // 3}"
        zone = "=CMD()" if (include_formula and i == 0) else rng.choice(zones)
        temp = round(rng.uniform(2.0, 28.0), 2)
        vib = round(rng.uniform(0.1, 5.0), 2)
        hrs = round(rng.uniform(2.0, 48.0), 2)
        score = round(
            min(100.0, max(0.0, 2.1 * temp + 4.5 * vib + 0.5 * hrs + (8.0 if zone == "Coastal" else 0.0) + rng.gauss(0, 2.0))),
            2,
        )
        grade = "Good" if score < 40 else ("Watch" if score < 65 else "Spoiled")
        lines.append(f"{batch},{zone},{temp},{vib},{hrs},{score},{grade}")
    return "\n".join(lines).encode("utf-8")


def _make_default_batch_csv():
    return (
        "product_category,avg_temp,max_temp,avg_humidity,temp_exposure_hours,humidity_exposure_hours,journey_duration_hours,violation_count\n"
        "dairy,4.0,5.2,72.0,0.0,0.0,8.0,0\n"
        "pharmaceutical,14.5,21.0,78.0,6.0,4.0,12.0,7\n"
    ).encode("utf-8")


@pytest.fixture
def env(tmp_path):
    class CasesTestConfig(TestConfig):
        CASES_DIR = tmp_path / "cases"

    app = create_app(config_class=CasesTestConfig, start_engine=False)
    with app.app_context():
        db.create_all()
        seed_database()
        with app.test_client() as client:
            admin_token = client.post(
                "/api/auth/login", json={"username": "admin", "password": "Admin@1234"}
            ).get_json()["token"]
            op_token = client.post(
                "/api/auth/login", json={"username": "operator", "password": "Operator@1234"}
            ).get_json()["token"]
            yield {
                "client": client,
                "admin": {"Authorization": f"Bearer {admin_token}"},
                "operator": {"Authorization": f"Bearer {op_token}"},
                "cases_dir": CasesTestConfig.CASES_DIR,
            }
        db.session.remove()
        db.drop_all()


def test_default_dataset_case_seeded_and_protected(env):
    client = env["client"]
    res = client.get("/api/cases")
    assert res.status_code == 200
    cases = res.get_json()["cases"]
    assert len(cases) >= 1
    default_case = cases[0]
    assert default_case["is_default"] is True
    assert default_case["status"] == "trained"
    assert default_case["row_count"] == 15000

    # Protected from deletion and overwrite training
    assert client.delete(f"/api/cases/{default_case['id']}", headers=env["admin"]).status_code == 400
    assert (
        client.post(
            f"/api/cases/{default_case['id']}/train",
            json={"task_type": "dual", "feature_columns": ["avg_temp"]},
            headers=env["admin"],
        ).status_code
        == 400
    )

    # Interactive single prediction on Default Case
    pred_res = client.post(
        f"/api/cases/{default_case['id']}/predict",
        json={
            "parameters": {
                "product_category": "pharmaceutical",
                "avg_temp": 15.0,
                "max_temp": 22.0,
                "avg_humidity": 70.0,
                "temp_exposure_hours": 5.0,
                "humidity_exposure_hours": 3.0,
                "journey_duration_hours": 10.0,
                "violation_count": 6,
            }
        },
        headers=env["operator"],
    )
    assert pred_res.status_code == 200
    pred = pred_res.get_json()["prediction"]
    assert pred["predicted_class"] in ("Low Risk", "Medium Risk", "High Risk")
    assert 0.0 <= pred["predicted_score"] <= 100.0
    assert len(pred["explanation"]["score_contributions"]) == 8

    # Batch CSV prediction on Default Case (JSON + downloadable CSV)
    batch_res = client.post(
        f"/api/cases/{default_case['id']}/predict-batch",
        data={"file": (io.BytesIO(_make_default_batch_csv()), "test_batch.csv")},
        content_type="multipart/form-data",
        headers=env["operator"],
    )
    assert batch_res.status_code == 200
    batch = batch_res.get_json()["batch"]
    assert batch["row_count"] == 2
    assert "predicted_risk_class" in batch["columns"]
    assert "predicted_risk_score" in batch["columns"]

    csv_res = client.post(
        f"/api/cases/{default_case['id']}/predict-batch?format=csv",
        data={"file": (io.BytesIO(_make_default_batch_csv()), "test_batch.csv")},
        content_type="multipart/form-data",
        headers=env["operator"],
    )
    assert csv_res.status_code == 200
    assert "text/csv" in csv_res.headers["Content-Type"]
    assert "attachment" in csv_res.headers["Content-Disposition"]


def test_custom_case_dual_train_predict_xai_and_batch(env):
    client = env["client"]
    raw_csv = _make_custom_csv(120)

    # 1. Create custom case as operator
    create_res = client.post(
        "/api/cases",
        data={
            "name": "Warehouse Vibration Study",
            "description": "Custom IoT sensor case with vibration + zone",
            "file": (io.BytesIO(raw_csv), "warehouse_sensors.csv"),
        },
        content_type="multipart/form-data",
        headers=env["operator"],
    )
    assert create_res.status_code == 201
    created = create_res.get_json()["case"]
    cid = created["id"]
    assert created["status"] == "draft"
    assert created["row_count"] == 120
    assert created["column_count"] == 7

    # 2. Train Dual (Classification + Regression) with GroupShuffleSplit by batch_id
    train_res = client.post(
        f"/api/cases/{cid}/train",
        json={
            "task_type": "dual",
            "feature_columns": ["zone", "ambient_temp", "vibration", "transit_hours"],
            "class_target": "quality_grade",
            "reg_target": "quality_score",
            "group_column": "batch_id",
            "hyperparameters": {"n_estimators": 40, "max_depth": 10, "min_samples_leaf": 2, "test_size": 0.2},
        },
        headers=env["operator"],
    )
    assert train_res.status_code == 200, train_res.get_json()
    trained = train_res.get_json()["case"]
    assert trained["status"] == "trained"
    assert trained["metrics"]["classification"]["accuracy"] > 0.5
    assert trained["metrics"]["regression"]["r2"] > 0.6
    assert len(trained["metrics"]["permutation_importance"]["regressor"]) == 4

    # 3. Single interactive prediction + exact Saabas algebraic identity check
    pred_res = client.post(
        f"/api/cases/{cid}/predict",
        json={"parameters": {"zone": "Coastal", "ambient_temp": 25.0, "vibration": 4.2, "transit_hours": 30.0}},
        headers=env["operator"],
    )
    assert pred_res.status_code == 200
    pred = pred_res.get_json()["prediction"]
    assert pred["predicted_class"] in ("Good", "Watch", "Spoiled")
    assert pred["predicted_score"] is not None

    expl = pred["explanation"]
    contrib_sum = sum(item["contribution"] for item in expl["score_contributions"])
    assert math.isclose(expl["score_base"] + contrib_sum, pred["predicted_score"], abs_tol=1e-2)

    # 4. Batch prediction + CSV formula injection sanitization check
    batch_csv = _make_custom_csv(10, include_formula=True)
    csv_res = client.post(
        f"/api/cases/{cid}/predict-batch?format=csv",
        data={"file": (io.BytesIO(batch_csv), "unlabeled.csv")},
        content_type="multipart/form-data",
        headers=env["operator"],
    )
    assert csv_res.status_code == 200
    text = csv_res.data.decode("utf-8")
    assert "'=CMD()" in text
    assert "predicted_quality_grade" in text
    assert "predicted_quality_score" in text

    # 5. Dataset download works
    dl_res = client.get(f"/api/cases/{cid}/dataset")
    assert dl_res.status_code == 200
    assert dl_res.data.startswith(b"batch_id,zone,ambient_temp,")

    # 6. Delete cleans up DB and files
    del_res = client.delete(f"/api/cases/{cid}", headers=env["operator"])
    assert del_res.status_code == 200
    assert not (env["cases_dir"] / str(cid)).exists()


def test_custom_case_classification_only_and_regression_only(env):
    client = env["client"]
    raw_csv = _make_custom_csv(80)
    cid = client.post(
        "/api/cases",
        data={"name": "Single Task Modes", "file": (io.BytesIO(raw_csv), "modes.csv")},
        content_type="multipart/form-data",
        headers=env["admin"],
    ).get_json()["case"]["id"]

    # Classification only
    r1 = client.post(
        f"/api/cases/{cid}/train",
        json={
            "task_type": "classification",
            "feature_columns": ["ambient_temp", "vibration", "zone"],
            "class_target": "quality_grade",
            "hyperparameters": {"n_estimators": 30},
        },
        headers=env["admin"],
    )
    assert r1.status_code == 200
    assert r1.get_json()["case"]["metrics"]["regression"] is None
    p1 = client.post(
        f"/api/cases/{cid}/predict",
        json={"parameters": {"ambient_temp": 5.0, "vibration": 0.5, "zone": "North"}},
        headers=env["admin"],
    )
    assert p1.status_code == 200
    assert p1.get_json()["prediction"]["predicted_score"] is None
    assert len(p1.get_json()["prediction"]["explanation"]["class_contributions"]) == 3

    # Retrain same case as Regression only
    r2 = client.post(
        f"/api/cases/{cid}/train",
        json={
            "task_type": "regression",
            "feature_columns": ["ambient_temp", "vibration", "transit_hours"],
            "reg_target": "quality_score",
            "hyperparameters": {"n_estimators": 30},
        },
        headers=env["admin"],
    )
    assert r2.status_code == 200
    assert r2.get_json()["case"]["metrics"]["classification"] is None
    p2 = client.post(
        f"/api/cases/{cid}/predict",
        json={"parameters": {"ambient_temp": 20.0, "vibration": 3.0, "transit_hours": 15.0}},
        headers=env["admin"],
    )
    assert p2.status_code == 200
    assert p2.get_json()["prediction"]["predicted_class"] is None
    assert p2.get_json()["prediction"]["predicted_score"] is not None


def test_security_and_validation_guardrails(env):
    client = env["client"]
    raw_csv = _make_custom_csv(60)

    # Unauthenticated upload rejected
    assert (
        client.post(
            "/api/cases",
            data={"name": "Anon", "file": (io.BytesIO(raw_csv), "a.csv")},
            content_type="multipart/form-data",
        ).status_code
        == 401
    )

    # Wrong extension rejected
    assert (
        client.post(
            "/api/cases",
            data={"name": "Bad Ext", "file": (io.BytesIO(raw_csv), "evil.txt")},
            content_type="multipart/form-data",
            headers=env["admin"],
        ).status_code
        == 400
    )

    # Too few rows (< 20) rejected
    tiny_csv = b"x,y\n1,A\n2,B\n3,A\n"
    assert (
        client.post(
            "/api/cases",
            data={"name": "Tiny", "file": (io.BytesIO(tiny_csv), "tiny.csv")},
            content_type="multipart/form-data",
            headers=env["admin"],
        ).status_code
        == 400
    )

    # Create valid case as admin; operator cannot delete admin's case (403)
    cid = client.post(
        "/api/cases",
        data={"name": "Admin Owned Case", "file": (io.BytesIO(raw_csv), "admin.csv")},
        content_type="multipart/form-data",
        headers=env["admin"],
    ).get_json()["case"]["id"]
    assert client.delete(f"/api/cases/{cid}", headers=env["operator"]).status_code == 403

    # Target overlapping feature rejected (400)
    assert (
        client.post(
            f"/api/cases/{cid}/train",
            json={
                "task_type": "classification",
                "feature_columns": ["ambient_temp", "quality_grade"],
                "class_target": "quality_grade",
            },
            headers=env["admin"],
        ).status_code
        == 400
    )

    # Predicting on untrained draft case rejected (400)
    assert (
        client.post(
            f"/api/cases/{cid}/predict",
            json={"parameters": {"ambient_temp": 10.0}},
            headers=env["admin"],
        ).status_code
        == 400
    )
