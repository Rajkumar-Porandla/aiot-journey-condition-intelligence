"""REST API endpoints for Dataset & ML Cases (Default + Custom CSV Upload)."""
import io
import os
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request, send_file
from werkzeug.utils import secure_filename

from ..auth import get_current_user, login_required
from ..extensions import db
from ..models import CasePrediction, DatasetCase
from ..services import case_ml_service, ml_service
from ..services.case_ml_service import CaseValidationError
from ..utils import ApiError, error_response, get_json

cases_bp = Blueprint("cases", __name__, url_prefix="/api/cases")


@cases_bp.errorhandler(ApiError)
def _handle_api_error(err):
    return error_response(err)


@cases_bp.errorhandler(CaseValidationError)
def _handle_validation_error(err):
    return jsonify({"error": str(err)}), 400


@cases_bp.errorhandler(ml_service.ModelUnavailable)
def _handle_model_unavailable(err):
    return jsonify({"error": str(err)}), 503


def _cases_root() -> Path:
    return Path(current_app.config["CASES_DIR"])


def _require_case(case_id: int) -> DatasetCase:
    case = db.session.get(DatasetCase, case_id)
    if not case:
        raise ApiError("Dataset case not found.", 404)
    return case


@cases_bp.get("")
def list_cases():
    cases = DatasetCase.query.order_by(DatasetCase.is_default.desc(), DatasetCase.created_at.desc()).all()
    return jsonify(
        {
            "cases": [c.to_summary() for c in cases],
            "serverless_ephemeral": bool(os.environ.get("VERCEL")),
        }
    )


@cases_bp.get("/<int:case_id>")
def get_case(case_id):
    case = _require_case(case_id)
    return jsonify(
        {
            "case": case.to_dict(include_predictions=True),
            "serverless_ephemeral": bool(os.environ.get("VERCEL")),
        }
    )


@cases_bp.post("")
@login_required
def create_case():
    if "file" not in request.files:
        raise ApiError("A CSV file ('file') is required.", 400)
    upload = request.files["file"]
    raw_filename = (upload.filename or "").strip()
    if not raw_filename:
        raise ApiError("Uploaded file must have a filename.", 400)
    if not raw_filename.lower().endswith(".csv"):
        raise ApiError("Only .csv files are supported.", 400)

    safe_name = secure_filename(raw_filename) or "uploaded_dataset.csv"
    if not safe_name.lower().endswith(".csv"):
        safe_name += ".csv"

    name = (request.form.get("name") or "").strip()
    if not name:
        raise ApiError("Case name is required.", 400)
    if len(name) > 120:
        raise ApiError("Case name is too long (max 120 characters).", 400)

    description = (request.form.get("description") or "").strip()[:1000]

    if DatasetCase.query.filter_by(name=name).first():
        raise ApiError(f"A dataset case named '{name}' already exists.", 409)

    raw_bytes = upload.read()
    df = case_ml_service.read_csv_bytes(raw_bytes)
    columns_meta, preview_rows = case_ml_service.profile_dataframe(df)
    suggested = case_ml_service.infer_default_config(columns_meta, row_count=len(df))

    case = DatasetCase(
        slug=case_ml_service.make_slug(name),
        name=name,
        description=description,
        is_default=False,
        dataset_filename=safe_name,
        row_count=int(len(df)),
        column_count=int(len(df.columns)),
        columns_meta=columns_meta,
        preview_rows=preview_rows,
        task_type=suggested["task_type"],
        feature_columns=suggested["feature_columns"],
        class_target=suggested["class_target"],
        reg_target=suggested["reg_target"],
        group_column=suggested["group_column"],
        hyperparameters={"n_estimators": 100, "max_depth": 14, "min_samples_leaf": 3, "test_size": 0.2},
        status="draft",
        created_by_id=g.current_user.id,
    )
    db.session.add(case)
    db.session.flush()

    try:
        case_ml_service.save_uploaded_csv(case.id, raw_bytes, _cases_root())
    except OSError as exc:
        db.session.rollback()
        raise ApiError(f"Unable to store uploaded dataset: {exc}", 500)

    db.session.commit()
    return (
        jsonify(
            {
                "case": case.to_dict(include_predictions=True),
                "suggested_config": suggested,
                "message": f"Dataset case '{case.name}' uploaded ({case.row_count:,} rows, {case.column_count} columns).",
            }
        ),
        201,
    )


@cases_bp.post("/<int:case_id>/train")
@login_required
def train_case(case_id):
    case = _require_case(case_id)
    if case.is_default:
        raise ApiError("The built-in Default Dataset Case is pre-trained and cannot be overwritten.", 400)

    data = get_json()
    try:
        result = case_ml_service.train_case_model(case, _cases_root(), data)
    except CaseValidationError as exc:
        case.status = "failed" if case.status != "trained" else case.status
        case.error_message = str(exc)
        db.session.commit()
        raise

    case.task_type = result["task_type"]
    case.feature_columns = result["feature_columns"]
    case.class_target = result["class_target"]
    case.reg_target = result["reg_target"]
    case.group_column = result["group_column"]
    case.hyperparameters = result["hyperparameters"]
    case.metrics = result["metrics"]
    case.model_version = result["model_version"]
    case.trained_at = result["trained_at"]
    case.status = "trained"
    case.error_message = None
    db.session.commit()

    return jsonify(
        {
            "case": case.to_dict(include_predictions=True),
            "message": f"Model trained successfully ({case.model_version}).",
        }
    )


@cases_bp.post("/<int:case_id>/predict")
def predict_case_single(case_id):
    case = _require_case(case_id)
    data = get_json()
    params = data.get("parameters") if isinstance(data.get("parameters"), dict) else data

    result = case_ml_service.predict_single(case, _cases_root(), params)

    current_user = get_current_user()
    pred_record = CasePrediction(
        case_id=case.id,
        user_id=current_user.id if current_user else None,
        input_parameters=result["input_parameters"],
        predicted_class=result["predicted_class"],
        class_probabilities=result["class_probabilities"],
        predicted_score=result["predicted_score"],
        explanation=result["explanation"],
    )
    db.session.add(pred_record)
    db.session.commit()

    return jsonify(
        {
            "prediction": pred_record.to_dict(),
            "model_version": result["model_version"],
            "task_type": result["task_type"],
        }
    )


@cases_bp.post("/<int:case_id>/predict-batch")
@login_required
def predict_case_batch(case_id):
    case = _require_case(case_id)
    if "file" not in request.files:
        raise ApiError("A CSV file ('file') is required for batch prediction.", 400)
    upload = request.files["file"]
    filename = (upload.filename or "").strip()
    if not filename or not filename.lower().endswith(".csv"):
        raise ApiError("Batch prediction requires a .csv file.", 400)

    raw_bytes = upload.read()
    out_df, summary = case_ml_service.predict_batch(case, _cases_root(), raw_bytes)

    if request.args.get("format", "").lower() == "csv":
        csv_bytes = case_ml_service.dataframe_to_safe_csv(out_df)
        return send_file(
            io.BytesIO(csv_bytes),
            mimetype="text/csv",
            as_attachment=True,
            download_name=f"predictions_{case.slug}.csv",
        )

    return jsonify(
        {
            "case_id": case.id,
            "case_name": case.name,
            "model_version": case.model_version,
            "batch": summary,
        }
    )


@cases_bp.get("/<int:case_id>/dataset")
def download_case_dataset(case_id):
    case = _require_case(case_id)
    path = case_ml_service.dataset_path_for(case, _cases_root())
    if not path.exists():
        raise ApiError("Dataset file not found on server.", 404)
    return send_file(
        path,
        mimetype="text/csv",
        as_attachment=True,
        download_name=case.dataset_filename or f"{case.slug}.csv",
    )


@cases_bp.delete("/<int:case_id>")
@login_required
def delete_case(case_id):
    case = _require_case(case_id)
    if case.is_default:
        raise ApiError("The built-in Default Dataset Case cannot be deleted.", 400)
    if g.current_user.role != "admin" and case.created_by_id != g.current_user.id:
        raise ApiError("Only an administrator or the case creator can delete this dataset case.", 403)

    name = case.name
    cid = case.id
    db.session.delete(case)
    db.session.commit()
    case_ml_service.delete_case_files(cid, _cases_root())
    return jsonify({"message": f"Dataset case '{name}' deleted successfully."})
