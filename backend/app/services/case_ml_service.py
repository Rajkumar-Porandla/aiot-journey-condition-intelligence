"""Dynamic dataset case profiling, Random Forest training, and explained predictions.

Supports both:
- the built-in Default Cold-Chain Dataset Case (backed by ``ml_service``), and
- user-uploaded custom CSV Dataset Cases with arbitrary numeric & categorical
  parameters, supporting classification, regression, or dual tasks, with exact
  Saabas tree path local explanations and grouped permutation importance.
"""
import io
import json
import logging
import math
import re
import shutil
import threading
import uuid
from collections import OrderedDict
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    mean_absolute_error,
    mean_squared_error,
    precision_recall_fscore_support,
    precision_score,
    r2_score,
    recall_score,
)
from sklearn.model_selection import GroupShuffleSplit, train_test_split

from ..config import ML_DIR
from ..core.explain import tree_contributions
from ..core.features import NUMERIC_FEATURES, build_feature_row
from ..core.product_defaults import CATEGORY_KEYS
from . import ml_service

log = logging.getLogger(__name__)

MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
MIN_ROWS = 20
MAX_ROWS = 25000
MAX_COLUMNS = 60
MAX_CATEGORIES_PER_COL = 40
PREVIEW_LIMIT = 10
BATCH_PREVIEW_LIMIT = 50
CACHE_MAX_ITEMS = 12


class CaseValidationError(ValueError):
    """Raised when uploaded CSV or training/prediction configuration is invalid."""


def _safe_float(val):
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, 4)


def _json_safe_cell(val):
    if val is None or (isinstance(val, float) and (math.isnan(val) or math.isinf(val))):
        return None
    if pd.isna(val):
        return None
    if isinstance(val, (np.integer,)):
        return int(val)
    if isinstance(val, (np.floating,)):
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else round(f, 4)
    if isinstance(val, (np.bool_, bool)):
        return str(val)
    return val


def sanitize_csv_cell(val):
    """Mitigate spreadsheet CSV formula injection on string cells."""
    if isinstance(val, str) and val and val[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + val
    return val


def make_slug(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:48] or "dataset-case"
    return f"{base}-{uuid.uuid4().hex[:6]}"


def read_csv_bytes(raw_bytes: bytes) -> pd.DataFrame:
    if not raw_bytes:
        raise CaseValidationError("Uploaded CSV file is empty.")
    if len(raw_bytes) > MAX_FILE_BYTES:
        raise CaseValidationError(f"CSV file exceeds maximum size of {MAX_FILE_BYTES // (1024 * 1024)} MB.")

    last_err = None
    df = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(raw_bytes), encoding=encoding)
            break
        except Exception as exc:
            last_err = exc
    if df is None:
        raise CaseValidationError(f"Unable to parse CSV file: {last_err}")

    df.columns = [str(c).strip() for c in df.columns]
    if any(not c for c in df.columns):
        raise CaseValidationError("CSV contains empty column headers. Please name every column.")
    if len(set(df.columns)) != len(df.columns):
        raise CaseValidationError("CSV contains duplicate column names. Each column header must be unique.")
    if len(df.columns) < 2:
        raise CaseValidationError("CSV must contain at least 2 columns (at least one feature and one target).")
    if len(df.columns) > MAX_COLUMNS:
        raise CaseValidationError(f"CSV exceeds maximum of {MAX_COLUMNS} columns.")
    if len(df) < MIN_ROWS:
        raise CaseValidationError(f"CSV must contain at least {MIN_ROWS} rows to train and validate a model.")
    if len(df) > MAX_ROWS:
        raise CaseValidationError(f"CSV exceeds maximum of {MAX_ROWS:,} rows for interactive training.")
    return df


def read_batch_csv_bytes(raw_bytes: bytes) -> pd.DataFrame:
    if not raw_bytes:
        raise CaseValidationError("Uploaded batch CSV file is empty.")
    if len(raw_bytes) > MAX_FILE_BYTES:
        raise CaseValidationError(f"CSV file exceeds maximum size of {MAX_FILE_BYTES // (1024 * 1024)} MB.")
    df = None
    last_err = None
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            df = pd.read_csv(io.BytesIO(raw_bytes), encoding=encoding)
            break
        except Exception as exc:
            last_err = exc
    if df is None:
        raise CaseValidationError(f"Unable to parse batch CSV file: {last_err}")
    df.columns = [str(c).strip() for c in df.columns]
    if len(df) == 0:
        raise CaseValidationError("Batch CSV contains no data rows.")
    if len(df) > MAX_ROWS:
        raise CaseValidationError(f"Batch CSV exceeds maximum of {MAX_ROWS:,} rows.")
    return df


def profile_dataframe(df: pd.DataFrame) -> tuple[list, list]:
    """Return (columns_meta, preview_rows) describing every column in ``df``."""
    columns_meta = []
    for col in df.columns:
        series = df[col]
        missing = int(series.isna().sum())
        non_null = series.dropna()
        unique_count = int(non_null.nunique())

        is_bool = pd.api.types.is_bool_dtype(series)
        is_num = (not is_bool) and pd.api.types.is_numeric_dtype(series)

        if is_num and len(non_null) > 0:
            numeric = pd.to_numeric(non_null, errors="coerce").dropna()
            columns_meta.append(
                {
                    "name": col,
                    "dtype": "numeric",
                    "missing": missing,
                    "unique_count": unique_count,
                    "min": _safe_float(numeric.min()) if len(numeric) else 0.0,
                    "max": _safe_float(numeric.max()) if len(numeric) else 1.0,
                    "mean": _safe_float(numeric.mean()) if len(numeric) else 0.0,
                    "median": _safe_float(numeric.median()) if len(numeric) else 0.0,
                    "std": _safe_float(numeric.std(ddof=0)) if len(numeric) else 0.0,
                }
            )
        else:
            as_str = non_null.astype(str).str.strip()
            vc = as_str.value_counts()
            top_cats = [str(k) for k in vc.index[:MAX_CATEGORIES_PER_COL].tolist()]
            columns_meta.append(
                {
                    "name": col,
                    "dtype": "categorical",
                    "missing": missing,
                    "unique_count": unique_count,
                    "categories": top_cats,
                    "top_value": top_cats[0] if top_cats else "",
                }
            )

    preview_rows = [
        {col: _json_safe_cell(row[col]) for col in df.columns}
        for _, row in df.head(PREVIEW_LIMIT).iterrows()
    ]
    return columns_meta, preview_rows


def infer_default_config(columns_meta: list, row_count: int = None) -> dict:
    """Suggest sensible initial task_type, targets, group column, and features for a CSV."""
    names = [c["name"] for c in columns_meta]
    col_map = {c["name"]: c for c in columns_meta}

    # Recognize standard cold-chain dataset columns immediately
    if "risk_class" in col_map and "risk_score" in col_map:
        features = [f for f in (["product_category"] + NUMERIC_FEATURES) if f in col_map]
        return {
            "task_type": "dual",
            "class_target": "risk_class",
            "reg_target": "risk_score",
            "group_column": "journey_id" if "journey_id" in col_map else None,
            "feature_columns": features,
        }

    # Identify ID-like columns (and pick a repeating one as group_column to prevent leakage)
    id_like = [c for c in names if c.lower() in ("id", "row_id", "index", "uuid") or c.lower().endswith("_id")]
    id_set = set(id_like)
    group_column = None
    for cid in id_like:
        u = col_map[cid]["unique_count"]
        if u >= 5 and (row_count is None or u <= row_count * 0.85):
            group_column = cid
            break

    # General heuristic: last column is target; detect dual score+status trailing pairs
    score_keywords = ("score", "index", "risk", "spoilage", "rating", "damage")
    target_col = names[-1]
    target_meta = col_map[target_col]

    if target_meta["dtype"] == "categorical" or target_meta["unique_count"] <= 10:
        class_target = target_col
        reg_target = None
        task_type = "classification"
        # Check if the preceding column is a numeric score/index companion target
        if len(names) >= 3:
            prev_col = names[-2]
            prev_meta = col_map[prev_col]
            if (
                prev_col not in id_set
                and prev_meta["dtype"] == "numeric"
                and any(kw in prev_col.lower() for kw in score_keywords)
            ):
                task_type = "dual"
                reg_target = prev_col
    else:
        task_type = "regression"
        class_target, reg_target = None, target_col

    excluded = {c for c in (class_target, reg_target, group_column) if c} | id_set
    features = [c for c in names if c not in excluded]
    if not features:
        features = [c for c in names if c not in (class_target, reg_target)]

    return {
        "task_type": task_type,
        "class_target": class_target,
        "reg_target": reg_target,
        "group_column": group_column,
        "feature_columns": features,
    }


# --------------------------------------------------------------------------
# Picklable preprocessor for custom cases (enables exact Saabas XAI)
# --------------------------------------------------------------------------
class CustomPreprocessor:
    """Explicit numeric median imputer + bounded one-hot encoder.

    Because the encoded matrix preserves a direct mapping from each original
    feature to its encoded column indices, Saabas tree path contributions and
    grouped permutation importance work identically to the built-in models.
    """

    def __init__(self, feature_columns: list, col_types: dict):
        self.feature_columns = list(feature_columns)
        self.col_types = {c: col_types[c] for c in self.feature_columns}
        self.numeric_medians = {}
        self.categories = {}
        self.top_categories = {}
        self.encoded_names = []
        self.feature_groups = {}

    def fit(self, df: pd.DataFrame):
        self.encoded_names = []
        self.feature_groups = {}
        col_idx = 0

        for col in self.feature_columns:
            if self.col_types[col] == "numeric":
                vals = pd.to_numeric(df[col], errors="coerce").dropna()
                med = float(vals.median()) if len(vals) else 0.0
                self.numeric_medians[col] = 0.0 if (math.isnan(med) or math.isinf(med)) else med
                self.encoded_names.append(col)
                self.feature_groups[col] = [col_idx]
                col_idx += 1
            else:
                vals = df[col].dropna().astype(str).str.strip()
                vc = vals.value_counts()
                cats = [str(k) for k in vc.index[:MAX_CATEGORIES_PER_COL].tolist()]
                if not cats:
                    cats = ["Unknown"]
                self.categories[col] = cats
                self.top_categories[col] = cats[0]
                indices = []
                for cat in cats:
                    self.encoded_names.append(f"{col}__{cat}")
                    indices.append(col_idx)
                    col_idx += 1
                self.feature_groups[col] = indices
        return self

    def transform_df(self, df: pd.DataFrame) -> np.ndarray:
        n = len(df)
        X = np.zeros((n, len(self.encoded_names)), dtype=np.float64)
        for col in self.feature_columns:
            indices = self.feature_groups[col]
            if self.col_types[col] == "numeric":
                med = self.numeric_medians[col]
                if col in df.columns:
                    arr = pd.to_numeric(df[col], errors="coerce").fillna(med).to_numpy(dtype=np.float64)
                    arr = np.where(np.isfinite(arr), arr, med)
                else:
                    arr = np.full(n, med, dtype=np.float64)
                X[:, indices[0]] = arr
            else:
                top = self.top_categories[col]
                cats = self.categories[col]
                if col in df.columns:
                    s = df[col].fillna(top).astype(str).str.strip()
                else:
                    s = pd.Series([top] * n)
                for cat, idx in zip(cats, indices):
                    X[:, idx] = (s == cat).to_numpy(dtype=np.float64)
        return X

    def transform_row(self, params: dict) -> tuple[np.ndarray, dict]:
        x = np.zeros(len(self.encoded_names), dtype=np.float64)
        cleaned = {}
        for col in self.feature_columns:
            indices = self.feature_groups[col]
            raw = params.get(col)
            if self.col_types[col] == "numeric":
                if raw is None or raw == "":
                    val = self.numeric_medians[col]
                else:
                    try:
                        val = float(raw)
                    except (TypeError, ValueError):
                        raise CaseValidationError(f"Parameter '{col}' must be a valid number.")
                    if not math.isfinite(val):
                        raise CaseValidationError(f"Parameter '{col}' must be a finite number.")
                x[indices[0]] = val
                cleaned[col] = round(val, 4)
            else:
                val = self.top_categories[col] if (raw is None or str(raw).strip() == "") else str(raw).strip()
                cleaned[col] = val
                for cat, idx in zip(self.categories[col], indices):
                    if val == cat:
                        x[idx] = 1.0
                        break
        return x, cleaned


# --------------------------------------------------------------------------
# Bundle cache & storage helpers
# --------------------------------------------------------------------------
class _BundleCache:
    def __init__(self, maxsize=CACHE_MAX_ITEMS):
        self.lock = threading.Lock()
        self.maxsize = maxsize
        self._store = OrderedDict()

    def get(self, key):
        with self.lock:
            val = self._store.get(key)
            if val is not None:
                self._store.move_to_end(key)
            return val

    def put(self, key, val):
        with self.lock:
            self._store[key] = val
            self._store.move_to_end(key)
            while len(self._store) > self.maxsize:
                self._store.popitem(last=False)

    def drop(self, key):
        with self.lock:
            self._store.pop(key, None)


_bundle_cache = _BundleCache()


def case_dir_for(cases_root: Path, case_id: int) -> Path:
    return Path(cases_root) / str(int(case_id))


def dataset_path_for(case, cases_root: Path) -> Path:
    if case.is_default:
        return Path(ML_DIR) / "data" / "synthetic_journeys.csv"
    return case_dir_for(cases_root, case.id) / "dataset.csv"


def bundle_path_for(case, cases_root: Path) -> Path:
    return case_dir_for(cases_root, case.id) / "model_bundle.joblib"


def save_uploaded_csv(case_id: int, raw_bytes: bytes, cases_root: Path) -> Path:
    cdir = case_dir_for(cases_root, case_id)
    cdir.mkdir(parents=True, exist_ok=True)
    path = cdir / "dataset.csv"
    path.write_bytes(raw_bytes)
    return path


def delete_case_files(case_id: int, cases_root: Path) -> None:
    _bundle_cache.drop(case_id)
    cdir = case_dir_for(cases_root, case_id)
    if cdir.exists():
        shutil.rmtree(cdir, ignore_errors=True)


# --------------------------------------------------------------------------
# Dynamic Training
# --------------------------------------------------------------------------
def _grouped_permutation_importance(model, X, y, feature_groups, scorer, n_repeats=3, seed=42):
    rng = np.random.default_rng(seed)
    baseline = scorer(y, model.predict(X))
    results = []
    for feat, idx in feature_groups.items():
        drops = []
        for _ in range(n_repeats):
            Xp = X.copy()
            perm = rng.permutation(len(Xp))
            Xp[:, idx] = Xp[perm][:, idx]
            drops.append(baseline - scorer(y, model.predict(Xp)))
        results.append(
            {
                "feature": feat,
                "label": feat,
                "importance": round(float(np.mean(drops)), 5),
                "std": round(float(np.std(drops)), 5),
            }
        )
    results.sort(key=lambda d: d["importance"], reverse=True)
    return results


def train_case_model(case, cases_root: Path, config: dict) -> dict:
    """Train Random Forest model(s) on ``case``'s uploaded CSV and persist bundle."""
    if case.is_default:
        raise CaseValidationError("The built-in Default Dataset Case is pre-trained and protected. Create a new case to train custom parameters.")

    csv_path = dataset_path_for(case, cases_root)
    if not csv_path.exists():
        raise CaseValidationError("Dataset CSV file for this case is missing on disk. Please upload a new case.")

    df = read_csv_bytes(csv_path.read_bytes())
    col_meta_map = {c["name"]: c for c in (case.columns_meta or [])}
    all_cols = set(df.columns)

    task_type = config.get("task_type")
    if task_type not in ("classification", "regression", "dual"):
        raise CaseValidationError("task_type must be 'classification', 'regression', or 'dual'.")

    feature_columns = config.get("feature_columns")
    if not isinstance(feature_columns, list) or len(feature_columns) == 0:
        raise CaseValidationError("Select at least one input feature column.")
    feature_columns = [str(c).strip() for c in feature_columns]
    if len(set(feature_columns)) != len(feature_columns):
        raise CaseValidationError("Duplicate feature columns selected.")
    missing_feats = [c for c in feature_columns if c not in all_cols]
    if missing_feats:
        raise CaseValidationError(f"Unknown feature column(s): {', '.join(missing_feats)}")

    class_target = config.get("class_target") or None
    reg_target = config.get("reg_target") or None
    group_column = config.get("group_column") or None

    if task_type in ("classification", "dual"):
        if not class_target or class_target not in all_cols:
            raise CaseValidationError("A valid classification target column is required.")
        if class_target in feature_columns:
            raise CaseValidationError("Classification target cannot also be selected as an input feature.")
    else:
        class_target = None

    if task_type in ("regression", "dual"):
        if not reg_target or reg_target not in all_cols:
            raise CaseValidationError("A valid regression target column is required.")
        if reg_target in feature_columns:
            raise CaseValidationError("Regression target cannot also be selected as an input feature.")
    else:
        reg_target = None

    if class_target and reg_target and class_target == reg_target:
        raise CaseValidationError("Classification target and regression target must be different columns.")

    if group_column:
        if group_column not in all_cols:
            raise CaseValidationError(f"Unknown group column: {group_column}")
        if group_column in feature_columns or group_column in (class_target, reg_target):
            raise CaseValidationError("Group column cannot overlap with feature or target columns.")

    # Hyperparameters (bounded for safe interactive & serverless execution)
    hp = config.get("hyperparameters") or {}
    try:
        n_estimators = max(20, min(200, int(hp.get("n_estimators", 120))))
        max_depth = max(4, min(24, int(hp.get("max_depth", 18))))
        min_samples_leaf = max(1, min(20, int(hp.get("min_samples_leaf", 2))))
        test_size = max(0.10, min(0.35, float(hp.get("test_size", 0.20))))
    except (TypeError, ValueError):
        raise CaseValidationError("Invalid hyperparameter values.")

    # Filter rows with valid target(s)
    work = df.copy()
    if class_target:
        work = work[work[class_target].notna()].copy()
        work[class_target] = work[class_target].astype(str).str.strip()
        work = work[work[class_target] != ""]
    if reg_target:
        work[reg_target] = pd.to_numeric(work[reg_target], errors="coerce")
        work = work[work[reg_target].notna()].copy()

    if len(work) < MIN_ROWS:
        raise CaseValidationError(f"Only {len(work)} valid rows remain after dropping empty targets (minimum {MIN_ROWS}).")

    y_cls = work[class_target].to_numpy() if class_target else None
    y_reg = work[reg_target].to_numpy(dtype=np.float64) if reg_target else None

    if y_cls is not None:
        unique_classes, counts = np.unique(y_cls, return_counts=True)
        if len(unique_classes) < 2:
            raise CaseValidationError("Classification target must have at least 2 distinct classes.")
        if len(unique_classes) > 30:
            raise CaseValidationError(
                f"Classification target has {len(unique_classes)} distinct classes (max 30). "
                "Consider Regression mode for continuous targets."
            )

    # Train/test split (leakage-free when group_column is provided)
    idx_all = np.arange(len(work))
    split_desc = f"Random train/test split ({int((1 - test_size) * 100)}/{int(test_size * 100)})"
    if group_column:
        groups = work[group_column].fillna("__missing__").astype(str).to_numpy()
        if len(np.unique(groups)) >= 5:
            splitter = GroupShuffleSplit(n_splits=1, test_size=test_size, random_state=42)
            train_idx, test_idx = next(splitter.split(idx_all, y_cls if y_cls is not None else y_reg, groups))
            split_desc = f"GroupShuffleSplit by '{group_column}' ({int((1 - test_size) * 100)}/{int(test_size * 100)})"
        else:
            train_idx, test_idx = train_test_split(idx_all, test_size=test_size, random_state=42)
    elif y_cls is not None:
        _, cls_counts = np.unique(y_cls, return_counts=True)
        can_stratify = int(cls_counts.min()) >= 2 and int(round(len(work) * test_size)) >= len(cls_counts)
        if can_stratify:
            train_idx, test_idx = train_test_split(idx_all, test_size=test_size, stratify=y_cls, random_state=42)
            split_desc = f"Stratified train/test split ({int((1 - test_size) * 100)}/{int(test_size * 100)})"
        else:
            train_idx, test_idx = train_test_split(idx_all, test_size=test_size, random_state=42)
    else:
        train_idx, test_idx = train_test_split(idx_all, test_size=test_size, random_state=42)

    # Fit preprocessor ONLY on training rows to avoid leakage
    col_types = {
        c: (col_meta_map[c]["dtype"] if c in col_meta_map else ("numeric" if pd.api.types.is_numeric_dtype(work[c]) else "categorical"))
        for c in feature_columns
    }
    preprocessor = CustomPreprocessor(feature_columns, col_types).fit(work.iloc[train_idx])
    X_train = preprocessor.transform_df(work.iloc[train_idx])
    X_test = preprocessor.transform_df(work.iloc[test_idx])

    common = dict(
        n_estimators=n_estimators,
        max_depth=max_depth,
        min_samples_leaf=min_samples_leaf,
        max_features=0.7,
        random_state=42,
        n_jobs=1,
    )

    clf = None
    reg = None
    classification_metrics = None
    regression_metrics = None
    perm_importance = {
        "method": "Grouped permutation importance on held-out test split (one-hot category columns shuffled jointly)."
    }

    if y_cls is not None:
        _, train_counts = np.unique(y_cls[train_idx], return_counts=True)
        imbalance_ratio = float(train_counts.max() / max(train_counts.min(), 1))
        # Use balanced class weights only under substantial imbalance so well-balanced
        # datasets retain calibrated decision boundaries and higher accuracy.
        cls_weight = "balanced_subsample" if imbalance_ratio >= 3.0 else None
        clf = RandomForestClassifier(class_weight=cls_weight, **common)
        clf.fit(X_train, y_cls[train_idx])
        pred_cls = clf.predict(X_test)
        labels = [str(c) for c in clf.classes_]
        p, r, f, s = precision_recall_fscore_support(y_cls[test_idx], pred_cls, labels=labels, zero_division=0)
        classification_metrics = {
            "accuracy": round(float(accuracy_score(y_cls[test_idx], pred_cls)), 4),
            "precision_macro": round(float(precision_score(y_cls[test_idx], pred_cls, average="macro", zero_division=0)), 4),
            "recall_macro": round(float(recall_score(y_cls[test_idx], pred_cls, average="macro", zero_division=0)), 4),
            "f1_macro": round(float(f1_score(y_cls[test_idx], pred_cls, average="macro", zero_division=0)), 4),
            "f1_weighted": round(float(f1_score(y_cls[test_idx], pred_cls, average="weighted", zero_division=0)), 4),
            "per_class": [
                {"class": c, "precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4), "f1": round(float(f[i]), 4), "support": int(s[i])}
                for i, c in enumerate(labels)
            ],
            "confusion_matrix": {
                "labels": labels,
                "matrix": confusion_matrix(y_cls[test_idx], pred_cls, labels=labels).tolist(),
            },
        }
        perm_importance["classifier"] = _grouped_permutation_importance(
            clf, X_test, y_cls[test_idx], preprocessor.feature_groups, accuracy_score, n_repeats=3
        )

    if y_reg is not None:
        reg = RandomForestRegressor(**common)
        reg.fit(X_train, y_reg[train_idx])
        pred_reg = reg.predict(X_test)
        regression_metrics = {
            "mae": round(float(mean_absolute_error(y_reg[test_idx], pred_reg)), 4),
            "rmse": round(float(np.sqrt(mean_squared_error(y_reg[test_idx], pred_reg))), 4),
            "r2": round(float(r2_score(y_reg[test_idx], pred_reg)), 4),
        }
        perm_importance["regressor"] = _grouped_permutation_importance(
            reg, X_test, y_reg[test_idx], preprocessor.feature_groups, r2_score, n_repeats=3
        )

    trained_at = datetime.now(timezone.utc)
    version = f"custom-rf-{trained_at.strftime('%Y%m%d%H%M%S')}"
    metrics = {
        "model_version": version,
        "trained_at": trained_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sklearn_version": sklearn.__version__,
        "task_type": task_type,
        "features": feature_columns,
        "encoded_feature_count": len(preprocessor.encoded_names),
        "classes": [str(c) for c in clf.classes_] if clf is not None else [],
        "hyperparameters": {
            "n_estimators": n_estimators,
            "max_depth": max_depth,
            "min_samples_leaf": min_samples_leaf,
            "test_size": test_size,
        },
        "dataset": {
            "filename": case.dataset_filename,
            "rows": int(len(work)),
            "train_rows": int(len(train_idx)),
            "test_rows": int(len(test_idx)),
            "split": split_desc,
        },
        "classification": classification_metrics,
        "regression": regression_metrics,
        "permutation_importance": perm_importance,
    }

    bundle = {
        "version": version,
        "task_type": task_type,
        "class_target": class_target,
        "reg_target": reg_target,
        "preprocessor": preprocessor,
        "classifier": clf,
        "regressor": reg,
        "metrics": metrics,
    }

    bpath = bundle_path_for(case, cases_root)
    bpath.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(bundle, bpath, compress=3)
    _bundle_cache.put(case.id, bundle)

    return {
        "task_type": task_type,
        "feature_columns": feature_columns,
        "class_target": class_target,
        "reg_target": reg_target,
        "group_column": group_column,
        "hyperparameters": metrics["hyperparameters"],
        "metrics": metrics,
        "model_version": version,
        "trained_at": trained_at.replace(tzinfo=None),
    }


def _load_custom_bundle(case, cases_root: Path) -> dict:
    cached = _bundle_cache.get(case.id)
    if cached is not None and cached.get("version") == case.model_version:
        return cached
    bpath = bundle_path_for(case, cases_root)
    if not bpath.exists():
        raise CaseValidationError("Trained model artifact not found. Please retrain this dataset case.")
    bundle = joblib.load(bpath)
    _bundle_cache.put(case.id, bundle)
    return bundle


# --------------------------------------------------------------------------
# Single & Batch Predictions
# --------------------------------------------------------------------------
def _aggregate_contributions(contrib_1d, preprocessor: CustomPreprocessor, cleaned_inputs: dict) -> list:
    items = []
    for feat, indices in preprocessor.feature_groups.items():
        total = float(np.sum(contrib_1d[indices]))
        items.append(
            {
                "feature": feat,
                "label": feat,
                "value": cleaned_inputs.get(feat),
                "contribution": round(total, 4),
            }
        )
    items.sort(key=lambda d: abs(d["contribution"]), reverse=True)
    return items


def _build_explanation_summary(items: list, base_val: float, pred_val: float, target_name: str, is_prob: bool = False) -> list:
    unit = "%" if is_prob else ""
    sentences = [
        f"Training baseline for '{target_name}' is {base_val:.2f}{unit}; "
        f"this prediction is {pred_val:.2f}{unit}."
    ]
    for it in items[:3]:
        c = it["contribution"]
        if abs(c) < 0.05:
            continue
        direction = "increased" if c > 0 else "decreased"
        sentences.append(f"{it['label']} ({it['value']}) {direction} the output by {abs(c):.2f}{unit}.")
    return sentences


def predict_single(case, cases_root: Path, params: dict) -> dict:
    """Run a single interactive prediction for either the Default Case or a Custom Case."""
    if case.status != "trained":
        raise CaseValidationError("This dataset case has not been trained yet. Configure parameters and click Train Model first.")

    if case.is_default:
        category = str(params.get("product_category") or CATEGORY_KEYS[0]).strip()
        if category not in CATEGORY_KEYS:
            raise CaseValidationError(f"product_category must be one of: {', '.join(CATEGORY_KEYS)}")
        stats = {}
        for feat in NUMERIC_FEATURES:
            raw = params.get(feat)
            if raw is None or raw == "":
                raise CaseValidationError(f"Parameter '{feat}' is required.")
            try:
                val = float(raw)
            except (TypeError, ValueError):
                raise CaseValidationError(f"Parameter '{feat}' must be a valid number.")
            if not math.isfinite(val):
                raise CaseValidationError(f"Parameter '{feat}' must be finite.")
            stats[feat] = val
        res = ml_service.predict_from_stats(category, stats)
        return {
            "input_parameters": res["features"],
            "predicted_class": res["risk_class"],
            "class_probabilities": res["class_probabilities"],
            "predicted_score": res["risk_score"],
            "explanation": res["explanation"],
            "model_version": res["model_version"],
            "task_type": "dual",
        }

    bundle = _load_custom_bundle(case, cases_root)
    preprocessor: CustomPreprocessor = bundle["preprocessor"]
    clf = bundle["classifier"]
    reg = bundle["regressor"]

    x_row, cleaned = preprocessor.transform_row(params)
    X = x_row.reshape(1, -1)

    predicted_class = None
    class_probabilities = None
    predicted_score = None
    explanation = {
        "method": "Tree path contributions (Saabas) computed from the trained Random Forest(s); "
        "prediction = base value + sum of feature contributions.",
        "summary": [],
    }

    if clf is not None:
        proba = clf.predict_proba(X)[0]
        classes = [str(c) for c in clf.classes_]
        cls_idx = int(np.argmax(proba))
        predicted_class = classes[cls_idx]
        class_probabilities = {c: round(float(p), 4) for c, p in zip(classes, proba)}
        clf_base, clf_contrib = tree_contributions(clf, x_row)
        cls_items = _aggregate_contributions(clf_contrib[:, cls_idx] * 100.0, preprocessor, cleaned)
        explanation["class_name"] = predicted_class
        explanation["class_base_probability"] = round(float(clf_base[cls_idx]) * 100.0, 4)
        explanation["class_contributions"] = cls_items
        if reg is None:
            explanation["summary"] = _build_explanation_summary(
                cls_items, float(clf_base[cls_idx]) * 100.0, float(proba[cls_idx]) * 100.0, f"P({predicted_class})", is_prob=True
            )

    if reg is not None:
        pred_val = float(reg.predict(X)[0])
        predicted_score = round(pred_val, 4)
        reg_base, reg_contrib = tree_contributions(reg, x_row)
        score_items = _aggregate_contributions(reg_contrib, preprocessor, cleaned)
        explanation["score_base"] = round(float(reg_base), 4)
        explanation["score_contributions"] = score_items
        explanation["summary"] = _build_explanation_summary(
            score_items, float(reg_base), pred_val, bundle["reg_target"] or "target", is_prob=False
        )

    return {
        "input_parameters": cleaned,
        "predicted_class": predicted_class,
        "class_probabilities": class_probabilities,
        "predicted_score": predicted_score,
        "explanation": explanation,
        "model_version": bundle["version"],
        "task_type": bundle["task_type"],
    }


def predict_batch(case, cases_root: Path, raw_bytes: bytes) -> tuple[pd.DataFrame, dict]:
    """Run batch predictions on an uploaded CSV and return (result_df, summary_dict)."""
    if case.status != "trained":
        raise CaseValidationError("This dataset case has not been trained yet. Train the model first.")

    df = read_batch_csv_bytes(raw_bytes)
    out_df = df.copy()

    if case.is_default:
        required = ["product_category"] + NUMERIC_FEATURES
        missing = [c for c in required if c not in df.columns]
        if missing:
            raise CaseValidationError(
                f"Batch CSV is missing required column(s) for Default Case: {', '.join(missing)}"
            )
        clf, reg, _ = ml_service.models.require()
        rows = []
        for row in df[required].itertuples(index=False):
            rec = row._asdict()
            cat = str(rec["product_category"]).strip()
            if cat not in CATEGORY_KEYS:
                raise CaseValidationError(
                    f"Invalid product_category '{cat}' in batch CSV. Expected one of: {', '.join(CATEGORY_KEYS)}"
                )
            rows.append(build_feature_row(cat, rec))
        X = np.array(rows, dtype=np.float64)
        pred_cls = [str(c) for c in clf.predict(X)]
        pred_scores = np.clip(reg.predict(X), 0.0, 100.0)
        out_df["predicted_risk_class"] = pred_cls
        out_df["predicted_risk_score"] = np.round(pred_scores, 2)
        summary = _batch_summary(out_df, "predicted_risk_class", "predicted_risk_score")
        return out_df, summary

    bundle = _load_custom_bundle(case, cases_root)
    preprocessor: CustomPreprocessor = bundle["preprocessor"]
    missing = [c for c in preprocessor.feature_columns if c not in df.columns]
    if missing:
        raise CaseValidationError(f"Batch CSV is missing required parameter column(s): {', '.join(missing)}")

    X = preprocessor.transform_df(df)
    cls_col = None
    reg_col = None
    if bundle["classifier"] is not None:
        cls_col = f"predicted_{bundle['class_target'] or 'class'}"
        out_df[cls_col] = [str(c) for c in bundle["classifier"].predict(X)]
    if bundle["regressor"] is not None:
        reg_col = f"predicted_{bundle['reg_target'] or 'score'}"
        out_df[reg_col] = np.round(bundle["regressor"].predict(X), 4)

    summary = _batch_summary(out_df, cls_col, reg_col)
    return out_df, summary


def _batch_summary(out_df: pd.DataFrame, cls_col, reg_col) -> dict:
    summary = {
        "row_count": int(len(out_df)),
        "columns": list(out_df.columns),
        "predicted_class_column": cls_col,
        "predicted_score_column": reg_col,
        "class_distribution": None,
        "score_stats": None,
        "preview": [
            {col: _json_safe_cell(row[col]) for col in out_df.columns}
            for _, row in out_df.head(BATCH_PREVIEW_LIMIT).iterrows()
        ],
    }
    if cls_col and cls_col in out_df.columns:
        vc = out_df[cls_col].value_counts()
        summary["class_distribution"] = {str(k): int(v) for k, v in vc.items()}
    if reg_col and reg_col in out_df.columns:
        vals = pd.to_numeric(out_df[reg_col], errors="coerce").dropna()
        if len(vals):
            summary["score_stats"] = {
                "min": round(float(vals.min()), 4),
                "max": round(float(vals.max()), 4),
                "mean": round(float(vals.mean()), 4),
                "median": round(float(vals.median()), 4),
            }
    return summary


def dataframe_to_safe_csv(df: pd.DataFrame) -> bytes:
    safe_df = df.copy()
    for col in safe_df.columns:
        if safe_df[col].dtype == object:
            safe_df[col] = safe_df[col].map(sanitize_csv_cell)
    return safe_df.to_csv(index=False).encode("utf-8")


# --------------------------------------------------------------------------
# Default built-in dataset case profiling (for auto-seeding)
# --------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _cached_default_case_payload() -> dict:
    csv_path = Path(ML_DIR) / "data" / "synthetic_journeys.csv"
    metrics_path = Path(ML_DIR) / "models" / "metrics.json"

    columns_meta = []
    preview_rows = []
    row_count = 0
    col_count = 0
    if csv_path.exists():
        df = pd.read_csv(csv_path)
        row_count = int(len(df))
        col_count = int(len(df.columns))
        columns_meta, preview_rows = profile_dataframe(df)

    metrics = None
    model_version = "rf-default"
    if metrics_path.exists():
        try:
            metrics = json.loads(metrics_path.read_text())
            model_version = metrics.get("model_version", model_version)
        except Exception:
            pass

    return {
        "slug": "default-cold-chain-dataset",
        "name": "Default Cold-Chain Journey Dataset (Built-In)",
        "description": (
            "Built-in synthetic cold-chain dataset (5,000 simulated journeys / 15,000 snapshots across 5 product "
            "categories) with pre-trained Random Forest Classifier & Regressor models."
        ),
        "is_default": True,
        "dataset_filename": "generated_dataset.csv",
        "row_count": row_count,
        "column_count": col_count,
        "columns_meta": columns_meta,
        "preview_rows": preview_rows,
        "task_type": "dual",
        "feature_columns": ["product_category"] + NUMERIC_FEATURES,
        "class_target": "risk_class",
        "reg_target": "risk_score",
        "group_column": "journey_id",
        "hyperparameters": (metrics or {}).get(
            "hyperparameters", {"n_estimators": 150, "max_depth": 16, "min_samples_leaf": 3, "test_size": 0.2}
        ),
        "status": "trained",
        "metrics": metrics,
        "model_version": model_version,
    }


def build_default_case_payload() -> dict:
    return dict(_cached_default_case_payload())
