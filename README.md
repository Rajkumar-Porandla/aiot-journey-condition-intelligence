# AIoT-Based Product Journey Condition Intelligence

> **Tagline:** "From Origin to Destination – Every Condition Matters."

An intelligent, software-only Advanced Internet of Things (AIoT) course project platform that simulates IoT sensor readings throughout a product's transportation journey, detects harmful environmental exposure, predicts product quality risk using genuine trained Machine Learning models (Random Forest Classifier & Regressor), explains risk factors via tree path decomposition, evaluates counterfactual What-If scenarios, compares multi-shipment journeys, and generates downloadable PDF audit reports.

---

## 🌟 Key Highlights

- **100% Software-Only & Zero Hardware Required:** Programmatic simulation of temperature, humidity, and GPS progression along journey corridors using an Ornstein-Uhlenbeck stochastic model.
- **Genuine Machine Learning (No Hardcoding):**
  - **Random Forest Classifier:** Predicts categorical risk (*Low Risk*, *Medium Risk*, *High Risk*) with **94.5% test accuracy** and **0.925 macro F1**.
  - **Random Forest Regressor:** Predicts continuous risk score (*0.0 to 100.0*) with **R² = 0.986** and **MAE = 2.99 points**.
  - Trained on **15,000 snapshot records** across **5,000 synthetic journeys** using grouped train/test splits by journey ID to prevent data leakage.
- **Explainable Machine Learning:**
  - Global Permutation Feature Importance evaluated on held-out test journeys.
  - Local tree path contributions (Saabas / TreeInterpreter method) decomposing individual predictions into exact feature points.
- **What-If Counterfactual Simulator:** Interactively alter average temperature, peak excursions, humidity, delay duration, and violation counts without changing original recorded telemetry.
- **Multi-Shipment Comparison:** Side-by-side journey benchmarking, environmental stress comparison, and automated safest route identification.
- **Downloadable PDF Audit Reports:** Automated PDF document generation using ReportLab with complete route metadata, threshold compliance tables, and ML risk breakdowns.
- **Interactive OpenStreetMap Mapping:** Real-time route tracking and animated vehicle markers using Leaflet without any paid API keys.

---

## 🛠️ Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, JavaScript (ES6+), React Router DOM v7, Chart.js, React-ChartJS-2, Leaflet, Vite |
| **Backend** | Python 3.11+, Flask REST API, Flask-CORS, python-dotenv |
| **Database** | SQLite with SQLAlchemy ORM (WAL mode enabled for concurrent simulator writes) |
| **Machine Learning** | Scikit-learn, Pandas, NumPy, Joblib, Tree Path Decomposition (Saabas method) |
| **PDF Reporting** | ReportLab |
| **Mapping** | Leaflet with OpenStreetMap tiles (100% free & open-source) |

---

## 🧠 Dataset & Machine Learning Methodology

### 1. Synthetic Dataset Generation
There is no external or third-party dataset—all training data is **synthetically generated programmatically in Python** and stored in `backend/ml/data/synthetic_journeys.csv` via `backend/ml/generate_dataset.py`.

1. **Stochastic IoT Telemetry Simulation (`backend/app/core/sensor_model.py`):**
   - Simulates **5,000 distinct product journeys** evenly distributed across the 5 product categories (`fruits_vegetables`, `dairy`, `frozen`, `pharmaceutical`, `flowers`).
   - Uses the exact same **mean-reverting AR(1) / Ornstein–Uhlenbeck random walk** engine as the live sensor simulator.
   - Randomly samples:
     - **Simulation mode:** `NORMAL` (33%), `WARNING` (37%), `CRITICAL` (30%)
     - **Excursion intensity:** `0.5` to `1.6`
     - **Planned journey duration:** log-uniform between **3 and 120 hours**
     - **Sampling interval:** `5`, `10`, `15`, `20`, or `30` simulated minutes
   - Simulates realistic temperature spikes, humidity fluctuations, cooling-unit degradation drift (in `CRITICAL` mode), and transport delays (which double excursion probability while idling).
2. **Mid-Journey & Final Snapshots:**
   - Captures **3 snapshots per journey** (at `35%`, `65%`, and `100%` completion) so the trained models work reliably both *in-transit* and *after delivery*.
   - **Total Dataset Size:** **15,000 rows** across **5,000 journeys** (`8,777` Low Risk, `2,456` Medium Risk, `3,767` High Risk).
3. **Target Labelling (`backend/app/core/risk_formula.py`):**
   - Each snapshot is summarized by `backend/app/core/exposure.py` (`analyze_readings`) and labelled (`0`–`100`) using a documented, product-specific exponential exposure formula plus Gaussian noise ($\mathcal{N}(0, 3)$):
     $$\text{risk} = 0.40\,S_{\text{temp}} + 0.17\,S_{\text{hum}} + 0.13\,S_{\text{peak}} + 0.10\,S_{\text{dur}} + 0.10\,S_{\text{viol}} + 0.10\,S_{\text{long}} + \varepsilon$$
   - Risk classes map from the numerical score: **Low Risk** (`< 35`), **Medium Risk** (`35–65`), and **High Risk** (`>= 65`).
   - *Note: This formula is used strictly to generate training labels. Live application predictions are always inferred from the trained Scikit-learn models.*

### 2. Models, Features & Training (`backend/ml/train_models.py`)
- **Input Features (12 columns, defined in `backend/app/core/features.py`):**
  - **7 Numeric Features:** `avg_temp`, `max_temp`, `avg_humidity`, `temp_exposure_hours`, `humidity_exposure_hours`, `journey_duration_hours`, `violation_count`
  - **5 One-Hot Encoded Category Columns:** `cat_fruits_vegetables`, `cat_dairy`, `cat_frozen`, `cat_pharmaceutical`, `cat_flowers`
- **Leakage-Free Split:** `GroupShuffleSplit` grouped by `journey_id` (`80/20` split → **4,000 training journeys / 12,000 rows** and **1,000 unseen test journeys / 3,000 rows**), guaranteeing snapshots from the same journey never span both sets.

| Model | Algorithm (Scikit-learn) | Output | Hyperparameters | Saved Artifact |
|---|---|---|---|---|
| **Model A (Classification)** | `RandomForestClassifier` | `Low Risk`, `Medium Risk`, `High Risk` (+ probabilities) | `n_estimators=150`, `max_depth=16`, `min_samples_leaf=3`, `class_weight="balanced"`, `random_state=42` | `backend/ml/models/risk_classifier.joblib` |
| **Model B (Regression)** | `RandomForestRegressor` | Continuous Risk Score (`0.0` – `100.0`) | `n_estimators=150`, `max_depth=16`, `min_samples_leaf=3`, `random_state=42` | `backend/ml/models/risk_regressor.joblib` |

- **Held-Out Test Evaluation (`backend/ml/models/metrics.json`):**
  - **Classifier:** Accuracy **94.53%** | Macro Precision **91.48%** | Macro Recall **94.19%** | Macro F1 **92.48%** | Weighted F1 **94.75%**
  - **Regressor:** MAE **2.99 points** | RMSE **4.10 points** | $R^2$ **0.9856**

### 3. Explainable AI (XAI) Algorithms
1. **Local Explanations — Saabas Tree Path Contributions (`backend/app/core/explain.py`):**
   - Traces each shipment's decision path across all 150 decision trees in the Random Forest (`TreeInterpreter` method), summing split-level value changes per feature and averaging across trees so that $\text{prediction} = \text{base\_value} + \sum_i \text{contribution}_i$.
   - Computed dynamically for every shipment prediction and What-If simulation in `backend/app/services/ml_service.py`.
2. **Global Feature Importance — Grouped Permutation Importance (`backend/ml/train_models.py`):**
   - Evaluated on the 1,000 held-out test journeys (5 repeats per feature; one-hot category columns permuted jointly) measuring the drop in Accuracy / $R^2$.
   - Primary risk drivers identified: **Temperature exposure duration**, **Humidity exposure duration**, **Maximum temperature**, and **Journey duration**.

---

## 📁 Project Architecture

```
IOT/
├── backend/
│   ├── app/
│   │   ├── core/              # Domain logic: sensor model, exposure rules, risk formula, features
│   │   ├── routes/            # REST API blueprints (Auth, Shipments, Sim, Alerts, ML, Reports, Dash)
│   │   ├── services/          # Background simulation engine, ML inference, analytics, database seed
│   │   ├── config.py          # App configuration & secure token generation
│   │   ├── extensions.py      # SQLAlchemy with SQLite WAL pragma
│   │   ├── models.py          # ORM models (Users, Shipments, Readings, Alerts, Predictions, Scenarios)
│   │   └── utils.py           # Parameter validation & error formatting
│   ├── ml/
│   │   ├── data/              # Generated synthetic dataset (5,000 journeys / 15,000 snapshots)
│   │   ├── models/            # Saved Joblib models & metrics.json evaluation summary
│   │   ├── generate_dataset.py# Synthetic dataset generator
│   │   └── train_models.py    # Random Forest training & permutation importance
│   ├── tests/                 # Pytest test suite
│   ├── requirements.txt       # Backend Python dependencies
│   └── run.py                 # Backend launch script
├── frontend/
│   ├── src/
│   │   ├── components/        # Layout, Persistent Sidebar Navigation
│   │   ├── context/           # AuthContext (JWT-style token state)
│   │   ├── pages/             # 10 Responsive Views (Dashboard, Shipments, Monitoring, ML, What-If, etc.)
│   │   ├── services/          # Central API client
│   │   ├── App.jsx            # Routing configuration
│   │   └── index.css          # Industrial IoT & SaaS Design System
│   ├── package.json           # Frontend dependencies
│   └── vite.config.js         # Vite configuration with API reverse proxy
└── README.md
```

---

## 🚀 Quickstart & Execution Guide

### Prerequisites
- Python 3.10+ (Python 3.11 recommended)
- Node.js 18+ and npm

---

### Step 1: Set Up & Launch the Backend

1. Navigate to the `backend` directory:
   ```bash
   cd backend
   ```

2. Create and activate a Python virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. Install backend dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. *(Optional — Already Pre-trained)* To regenerate the 5,000-journey dataset and retrain models:
   ```bash
   python -m ml.generate_dataset
   python -m ml.train_models
   ```

5. Run automated tests to verify API endpoints:
   ```bash
   PYTHONPATH=. pytest tests/
   ```

6. Start the Flask REST API server (runs on port 5001):
   ```bash
   python run.py
   ```
   *Note: On first startup, the database automatically seeds 5 demonstration shipments across all product categories with simulated sensor readings, alerts, and trained ML predictions.*

---

### Step 2: Set Up & Launch the Frontend

1. In a new terminal window, navigate to the `frontend` directory:
   ```bash
   cd frontend
   ```

2. Install npm dependencies:
   ```bash
   npm install
   ```

3. Start the Vite development server:
   ```bash
   npm run dev
   ```

4. Open your browser and navigate to:
   ```
   http://localhost:5173
   ```

---

## 🔑 Default Credentials

The system comes pre-configured with two user roles:

| Role | Username | Password | Access Scope |
|---|---|---|---|
| **Administrator** | `admin` | `Admin@1234` | Full access, user management, profile creation, and simulation controls |
| **Operator** | `operator` | `Operator@1234` | Fleet monitoring, What-If scenarios, comparisons, and PDF downloads |

*You can also register custom accounts directly on the login page.*

---

## 📦 Nine Core Application Modules

1. **Authentication & Dashboard:** Secure token authentication, executive summary cards, risk distribution charts, and shipment status tracking.
2. **Shipment Management:** Full CRUD operations for consignments with unique ID generation (`SHP-DAIR-XXXXXX`), origin/destination selection, and transport modes.
3. **Automatic IoT Sensor Simulator:** Threaded background engine simulating realistic temperature, humidity, and GPS readings with `NORMAL`, `WARNING`, and `CRITICAL` excursion modes. Includes Start, Pause, Resume, and Stop controls.
4. **Harmful Exposure Detection Engine:** Duration-aware severity rating (`Low`, `Medium`, `High`, `Critical`) distinguishing brief crossings from extended damaging excursions.
5. **Machine Learning Prediction Engine:** Random Forest Classifier & Regressor evaluated against held-out journeys (Accuracy: 94.5%, R²: 0.986).
6. **Explainable ML:** Global permutation importance and local tree path decomposition (Saabas method) showing exact point contributions for temperature, humidity, and duration.
7. **What-If Journey Simulator:** Signature feature allowing interactive condition experimentation on existing consignments without altering raw telemetry.
8. **Shipment Risk Comparison:** Side-by-side journey benchmarking, environmental stress history comparison, and automated safest journey determination.
9. **Journey Condition Reports:** Downloadable publication-quality PDF reports generated with ReportLab.

---

## 🎓 Academic Course Project Notice

All sensor telemetry and environmental readings are synthesized programmatically for educational and research demonstration. Machine Learning predictions reflect simulated environmental quality risk estimates and do not represent physical sensor readings or certified laboratory spoilage release certifications.

