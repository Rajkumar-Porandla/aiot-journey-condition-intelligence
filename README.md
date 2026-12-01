# AIoT-Based Product Journey Condition Intelligence

> **"From Origin to Destination – Every Condition Matters."**

A complete, software-only **Advanced Internet of Things (AIoT)** course project platform that combines **virtual IoT telemetry simulation**, **duration-aware harmful exposure detection**, **genuine trained Machine Learning models**, **Explainable AI (XAI)**, **counterfactual What-If simulation**, **multi-shipment benchmarking**, and **automated PDF audit reporting** for perishable cold-chain logistics.

- **Live Deployment:** https://aiot-journey-condition-intelligence.vercel.app
- **Source Repository:** https://github.com/Rajkumar-Porandla/aiot-journey-condition-intelligence
- **Architecture:** 100% software-based, free & open-source stack (zero physical hardware or paid APIs required)

---

## Table of Contents

1. [Project Overview & Problem Statement](#1-project-overview--problem-statement)
2. [System Architecture](#2-system-architecture)
3. [IoT Layer: Virtual Sensor Simulation Engine](#3-iot-layer-virtual-sensor-simulation-engine)
4. [Product Profiles & Harmful Exposure Detection](#4-product-profiles--harmful-exposure-detection)
5. [AI/ML Layer: Dataset, Trained Models & Explainable AI](#5-aiml-layer-dataset-trained-models--explainable-ai)
6. [Nine Core Application Modules](#6-nine-core-application-modules)
7. [Database Schema & REST API Reference](#7-database-schema--rest-api-reference)
8. [Technology Stack & Repository Structure](#8-technology-stack--repository-structure)
9. [Installation & Local Execution](#9-installation--local-execution)
10. [Tutor Presentation Walkthrough (End-to-End Demo)](#10-tutor-presentation-walkthrough-end-to-end-demo)
11. [Testing, Security & Verification Summary](#11-testing-security--verification-summary)
12. [Academic Course Project Notice](#12-academic-course-project-notice)

---

## 1. Project Overview & Problem Statement

Temperature- and humidity-sensitive goods—such as vaccines, dairy, frozen seafood, fresh produce, and cut flowers—frequently suffer unseen quality degradation during transit due to refrigeration drift, door openings, transport delays, and ambient spikes. Simple threshold-only loggers trigger noisy false alarms without estimating cumulative product quality impact.

**AIoT-Based Product Journey Condition Intelligence** solves this by uniting two pillars:
- **IoT (Internet of Things):** Continuous, automated telemetry generation (temperature, relative humidity, GPS coordinates, and timestamps) with lifecycle controls and duration-aware anomaly tracking.
- **AI (Artificial Intelligence):** Genuine trained Random Forest models (classification + regression) with mathematical local and global explainability and a counterfactual *What-If* simulator.

---

## 2. System Architecture

```mermaid
flowchart LR
    subgraph IoT["IoT Simulation Layer (Python)"]
        SM["Stochastic Sensor Model<br/>(Temp, Humidity, GPS, Delays)"]
        BG["Background Daemon Thread<br/>(Start / Pause / Resume / Stop)"]
        EX["Exposure Tracker<br/>(Duration-Aware Severity Rules)"]
        SM --> BG --> EX
    end

    subgraph Data["Persistence Layer"]
        DB[("SQLite + SQLAlchemy ORM<br/>(WAL Mode, 7 Tables)")]
    end

    subgraph AI["AI / ML & Reporting Layer"]
        RF["Trained Random Forests<br/>(Classifier + Regressor via Joblib)"]
        XAI["Explainable AI<br/>(Saabas Tree Paths + Permutation)"]
        PDF["ReportLab PDF Engine<br/>(Downloadable Audit Reports)"]
    end

    subgraph Web["Presentation Layer (React 19 + Mobile HIG)"]
        UI["Dashboard, Live Maps (Leaflet),<br/>Charts (Chart.js), What-If & Compare"]
    end

    BG --> DB
    EX --> DB
    DB <--> RF
    RF --> XAI
    DB --> PDF
    RF --> PDF
    DB <--> UI
    XAI --> UI
    PDF --> UI
```

---

## 3. IoT Layer: Virtual Sensor Simulation Engine

Because this is an individual software-only course project, physical microcontrollers (ESP32/Arduino) and hardware sensors (DHT22/DS18B20/NEO-6M GPS) are replaced by a **faithful software digital-twin IoT engine** (`backend/app/core/sensor_model.py` and `backend/app/services/simulation_engine.py`).

### Virtual IoT Telemetry Packet
Every active shipment emits structured telemetry records persisted in SQLite (`sensor_readings`):
- `temperature` (°C) — simulated cargo-bay temperature sensor
- `humidity` (% RH) — simulated relative humidity sensor
- `latitude` & `longitude` — simulated GPS tracker progressing along a curved route corridor between origin and destination with realistic GPS jitter
- `timestamp` (accelerated virtual journey clock) & `recorded_at` (wall-clock ingestion time)
- `progress` (`0.0` → `1.0`), `is_delayed`, `temp_violation`, `humidity_violation`

### Physical Signal Model (Not Static Data)
Rather than replaying static CSV rows, readings are generated dynamically using a **mean-reverting AR(1) / Ornstein–Uhlenbeck stochastic process**:
- Each shipment starts at a randomized set-point within its product profile's safe envelope and fluctuates naturally with Gaussian sensor noise.
- Event probabilities are time-normalized against a 15-minute reference step so journeys behave consistently regardless of the configured sampling interval (`5`, `15`, or `30` virtual minutes per tick).
- **Transport Delays:** Random idling/traffic stops pause GPS progression and double the probability of thermal/humidity excursions (simulating idling reefers or door openings).

### Three Operational Simulation Modes

| Mode | Simulated Physical Behavior | Typical Outcome |
|---|---|---|
| **`NORMAL`** | Conditions remain tightly regulated inside the product's safe temperature and humidity range with minor routine delays. | Low Risk, 0 exposure alerts |
| **`WARNING`** | Occasional short temperature spikes (`+0.5` to `+3.5 °C` beyond bounds) and humidity deviations (`2–8% RH`), lasting `15–45` virtual minutes. | Low to Medium Risk, Low/Medium alerts |
| **`CRITICAL`** | Repeated, prolonged excursions (`45–150` min, up to `+8 °C` beyond bounds), gradual cooling-unit degradation drift (`+0.12 °C/hr`), and extended delays. | Medium to High Risk, High/Critical alerts |

### Runtime Engine & Persistence
- **Background Daemon Thread:** A thread-safe `SimulationEngine` polls active (`In Transit`) shipments every `0.5s` and emits new readings at each shipment's configured real-time interval (`1–60s` wall time per reading).
- **Lifecycle State Machine:** Full support for **Start**, **Pause**, **Resume**, **Stop**, and **Complete**—with full simulator state serialized as JSON in SQLite so paused/in-transit journeys survive restarts.
- **SQLite WAL Mode:** Write-Ahead Logging (`PRAGMA journal_mode=WAL`) allows concurrent telemetry writes from the background simulator while the REST API serves live charts and maps without lock contention.
- **Periodic Auto-Inference:** Automatically runs the trained ML models every `12` readings and upon journey completion.

---

## 4. Product Profiles & Harmful Exposure Detection

### Supported Product Categories (Demonstration Defaults)
Defined in `backend/app/core/product_defaults.py` (users can also create and edit custom profiles in the UI):

| Product Category | Demo Temp Range | Demo Humidity Range | Sensitivity | Grace Period |
|---|---|---|---|---|
| **Fruits and Vegetables** | `4.0 °C` to `12.0 °C` | `80%` to `95% RH` | Medium (`1.0×`) | 30 min |
| **Dairy Products** | `2.0 °C` to `6.0 °C` | `60%` to `85% RH` | High (`1.3×`) | 15 min |
| **Frozen Products** | `-25.0 °C` to `-15.0 °C` | `50%` to `90% RH` | High (`1.3×`) | 15 min |
| **Pharmaceutical Products** | `2.0 °C` to `8.0 °C` | `35%` to `60% RH` | Very High (`1.6×`) | 0 min |
| **Flowers** | `1.0 °C` to `8.0 °C` | `80%` to `95% RH` | Medium (`1.0×`) | 30 min |

*(These are documented demonstration defaults for an academic prototype, not universal regulatory storage standards.)*

### Duration-Aware Exposure Detection Engine (`backend/app/core/exposure.py`)
Brief momentary threshold crossings are **not** treated identically to prolonged excursions. Consecutive out-of-range readings are tracked as continuous **exposure episodes** (`TEMPERATURE_HIGH`, `TEMPERATURE_LOW`, `HUMIDITY_HIGH`, `HUMIDITY_LOW`):

$$\text{severity\_score} = M_{\text{sensitivity}} \times \left( 60 \cdot \min\!\left(\frac{\text{peak\_deviation}}{\text{range\_span}}, 1.5\right) \cdot W_{\text{type}} + 12 \cdot \min\!\left(\text{duration\_hours}, 6\right) \right)$$

- **Type Weights ($W_{\text{type}}$):** Temperature = `1.0`, Humidity = `0.6`.
- **Alert Suppression (Grace Period):** An alert (`ALT-XXXXXXXX`) is emitted only after an episode exceeds the product's grace period **or** immediately reaches High severity (`score >= 40`).
- **Severity Bands:** `Low` (`< 20`) · `Medium` (`20–39`) · `High` (`40–64`) · `Critical` (`>= 65`). Severity can escalate as an episode persists and closes cleanly when conditions recover.

---

## 5. AI/ML Layer: Dataset, Trained Models & Explainable AI

### 5.1 Synthetic Dataset Generation (`backend/ml/generate_dataset.py`)
There is no external or third-party dataset—all training data is **synthetically generated programmatically in Python** and saved to `backend/ml/data/synthetic_journeys.csv`:

1. **5,000 Simulated Journeys:** Uses the exact same Ornstein–Uhlenbeck sensor engine (`sensor_model.py`) across all 5 categories, sampling `NORMAL` (33%), `WARNING` (37%), and `CRITICAL` (30%) modes, excursion intensities (`0.5–1.6`), planned durations (`3–120` hours log-uniform), and reading intervals (`5–30` min).
2. **15,000 Journey Snapshots:** Captures 3 snapshots per journey (at `35%`, `65%`, and `100%` progress) so models accurately score shipments both *mid-journey* and *post-delivery*.
   - **Class Distribution:** `8,777` Low Risk · `2,456` Medium Risk · `3,767` High Risk.
3. **Documented Target Formula (`backend/app/core/risk_formula.py`):** Each snapshot is summarized via `analyze_readings` and labelled (`0–100`) using product-specific exponential exposure tolerances plus Gaussian noise $\varepsilon \sim \mathcal{N}(0, 3)$:
   $$\text{risk} = 0.40\,S_{\text{temp}} + 0.17\,S_{\text{hum}} + 0.13\,S_{\text{peak}} + 0.10\,S_{\text{dur}} + 0.10\,S_{\text{viol}} + 0.10\,S_{\text{long}} + \varepsilon$$
   - Classes map as: **Low Risk** (`< 35`), **Medium Risk** (`35–65`), **High Risk** (`>= 65`).
   - *Live predictions never invoke this formula—they are always generated by the trained Scikit-learn models.*

### 5.2 Features, Algorithms & Training (`backend/ml/train_models.py`)
- **Input Features (12 columns, `backend/app/core/features.py`):**
  - **7 Numeric:** `avg_temp`, `max_temp`, `avg_humidity`, `temp_exposure_hours`, `humidity_exposure_hours`, `journey_duration_hours`, `violation_count`
  - **5 One-Hot Encoded Category Flags:** `cat_fruits_vegetables`, `cat_dairy`, `cat_frozen`, `cat_pharmaceutical`, `cat_flowers`
- **Leakage-Free Validation:** **`GroupShuffleSplit`** grouped by `journey_id` (`80/20` split → **4,000 train journeys / 12,000 rows** vs. **1,000 unseen test journeys / 3,000 rows**), ensuring snapshots of the same journey never appear in both train and test sets.

| Model | Algorithm (Scikit-learn 1.9) | Prediction Target | Hyperparameters | Serialized File |
|---|---|---|---|---|
| **Model A (Classifier)** | `RandomForestClassifier` | `Low Risk` / `Medium Risk` / `High Risk` + probabilities | `n_estimators=150`, `max_depth=16`, `min_samples_leaf=3`, `class_weight="balanced"`, `random_state=42` | `backend/ml/models/risk_classifier.joblib` |
| **Model B (Regressor)** | `RandomForestRegressor` | Continuous Risk Score (`0.0` – `100.0`) | `n_estimators=150`, `max_depth=16`, `min_samples_leaf=3`, `random_state=42` | `backend/ml/models/risk_regressor.joblib` |

### 5.3 Held-Out Test Evaluation Metrics (`backend/ml/models/metrics.json`)

| Task | Metric | Score |
|---|---|---|
| **Classification (Model A)** | Test Accuracy | **94.53%** |
| **Classification (Model A)** | Macro Precision / Recall / F1 | **91.48%** / **94.19%** / **92.48%** |
| **Classification (Model A)** | Weighted F1-Score | **94.75%** |
| **Regression (Model B)** | Mean Absolute Error (MAE) | **2.99 points** |
| **Regression (Model B)** | Root Mean Squared Error (RMSE) | **4.10 points** |
| **Regression (Model B)** | Coefficient of Determination ($R^2$) | **0.9856** |

### 5.4 Explainable Machine Learning (XAI)
1. **Local Feature Contributions — Saabas Tree Path Decomposition (`backend/app/core/explain.py`):**
   - Traces each shipment through every split across all 150 decision trees (`TreeInterpreter` algorithm), attributing node-to-node prediction shifts to each feature and averaging across trees.
   - Guarantees exact additive decomposition (verified to floating-point precision $\le 1.42 \times 10^{-14}$):
     $$\text{predicted\_score} = \text{base\_value} + \sum_{i} \text{contribution}_i$$
   - Rendered as directional (+/- points) bar charts and plain-English risk summaries per shipment.
2. **Global Feature Importance — Grouped Permutation Importance (`backend/ml/train_models.py`):**
   - Shuffles each logical feature group (permuting all 5 one-hot category columns jointly) across 5 repeats on the 1,000 unseen test journeys and measures accuracy / $R^2$ drop.
   - Top global drivers: **Temperature exposure duration**, **Humidity exposure duration**, **Maximum temperature**, and **Journey duration**.

---

## 6. Nine Core Application Modules

| # | Module | Key Implemented Capabilities |
|---|---|---|
| **1** | **Authentication & Executive Dashboard** | Secure `scrypt` password hashing, signed expiring bearer tokens with server-side logout revocation (`token_version`), Admin & Operator RBAC, 6 KPI summary cards, live environmental telemetry overview, Doughnut risk chart, Bar status chart, and recent activity tables. |
| **2** | **Shipment Management** | Auto-generated unique IDs (`SHP-XXXX-XXXXXX`), Create/Edit/Inspect/Delete modals (with admin RBAC & cascade warnings), offline location gazetteer (32 Indian & international hubs), and category/status filtering. |
| **3** | **Automatic IoT Sensor Simulator & Live Monitoring** | Start/Pause/Resume/Stop/Complete controls, selectable `NORMAL`/`WARNING`/`CRITICAL` modes, live 2-second polling, Chart.js temperature & humidity plots with threshold overlays, and interactive Leaflet/OpenStreetMap live GPS tracking. |
| **4** | **Harmful Exposure Detection** | Duration-aware episode tracking, grace-period noise filtering, 4-tier severity (`Low` / `Medium` / `High` / `Critical`), active vs. resolved status filtering, and detailed human-readable incident descriptions. |
| **5** | **ML Risk Prediction Engine** | Live inference via loaded Joblib Random Forests (auto-run during journeys + manual on-demand trigger), prediction history persistence, and full model evaluation dashboard. |
| **6** | **Explainable Machine Learning** | Global permutation importance chart + per-shipment Saabas tree path contribution charts and factor-group summaries. |
| **7** | **What-If Journey Simulator** | Interactive 6-slider counterfactual lab (avg temp, peak temp, avg humidity, temp exposure hours, humidity exposure hours, journey duration, violations) running both trained models **without mutating real telemetry**, plus persistent saved scenarios. |
| **8** | **Shipment Risk Comparison** | Multi-shipment side-by-side comparison cards, comparative risk & exposure bar charts, cross-category advisory warnings, and automated **Safest Journey Identification**. |
| **9** | **Journey Condition Reports** | On-demand downloadable PDF audit reports generated with ReportLab containing shipment overview, threshold compliance tables, ML risk score, top XAI drivers, exposure incident log, and generation timestamp. |

---

## 7. Database Schema & REST API Reference

### Database Tables (SQLite + SQLAlchemy ORM — `backend/app/models.py`)
1. `users` — accounts, hashed passwords, roles (`admin` / `operator`), `token_version`
2. `product_profiles` — category defaults & custom environmental bounds + sensitivity
3. `shipments` — consignment metadata, route coordinates, status, serialized simulator state
4. `sensor_readings` — time-series temperature, humidity, GPS coordinates, violation flags
5. `exposure_alerts` — duration-aware exposure episodes, peak values, severity, active state
6. `ml_predictions` — persisted risk class, probabilities, score, features, and XAI breakdown
7. `simulation_scenarios` — saved What-If counterfactual comparisons (isolated from real telemetry)
8. `dataset_cases` — built-in Default Dataset Case + user-uploaded custom CSV cases, schema metadata, hyperparameters, and trained metrics
9. `case_predictions` — single interactive prediction history with Saabas XAI attributions per dataset case

### REST API Endpoints

| Domain | Endpoints |
|---|---|
| **Authentication** | `POST /api/auth/register` · `POST /api/auth/login` · `GET /api/auth/me` · `POST /api/auth/logout` |
| **Dashboard** | `GET /api/dashboard/stats` |
| **Product Profiles** | `GET /api/products` · `GET /api/products/:id` · `POST /api/products` *(admin)* · `PUT /api/products/:id` *(admin)* |
| **Shipments** | `GET /api/shipments` · `POST /api/shipments` · `GET /api/shipments/:id` · `PUT /api/shipments/:id` · `DELETE /api/shipments/:id` *(admin)* · `GET /api/shipments/locations` |
| **IoT Simulation** | `POST /api/simulation/start/:id` · `POST /api/simulation/pause/:id` · `POST /api/simulation/resume/:id` · `POST /api/simulation/stop/:id` · `POST /api/simulation/complete/:id` · `GET /api/readings/:shipment_id` |
| **Exposure Alerts** | `GET /api/alerts` · `GET /api/alerts/:shipment_id` |
| **ML, XAI & What-If** | `GET /api/ml/metrics` · `GET /api/ml/dataset` · `POST /api/predict/:shipment_id` · `GET /api/predictions/:shipment_id` · `POST /api/simulator/what-if` · `GET /api/simulator/scenarios/:shipment_id` |
| **Dataset & Model Cases** | `GET /api/cases` · `GET /api/cases/:id` · `POST /api/cases` *(CSV upload)* · `POST /api/cases/:id/train` · `POST /api/cases/:id/predict` · `POST /api/cases/:id/predict-batch` · `GET /api/cases/:id/dataset` · `DELETE /api/cases/:id` |
| **Comparison & PDF** | `POST /api/compare` · `GET /api/reports/:shipment_id/pdf` |

---

## 8. Technology Stack & Repository Structure

| Layer | Technologies |
|---|---|
| **Frontend** | React 19, Vite 8, React Router DOM 7, Chart.js (`react-chartjs-2`), Leaflet + OpenStreetMap, Apple-HIG Responsive Mobile CSS |
| **Backend** | Python 3.11, Flask 3.1, Flask-SQLAlchemy, Flask-CORS, `itsdangerous`, `python-dotenv` |
| **Database** | SQLite (WAL mode) + SQLAlchemy 2 ORM |
| **Machine Learning & XAI** | Scikit-learn, Pandas, NumPy, Joblib, Saabas Tree Path Decomposition |
| **Reporting & Deployment** | ReportLab (PDF), Pytest (132 tests), Oxlint, Vercel Multi-Service (`frontend` + `backend`) |

```text
IOT/
├── backend/
│   ├── api/index.py           # Vercel serverless Flask entrypoint
│   ├── app/
│   │   ├── core/              # Pure logic: sensor_model, exposure, risk_formula, features, explain, locations
│   │   ├── routes/            # 8 REST API blueprints (auth, dashboard, products, shipments, sim, alerts, ml, reports)
│   │   ├── services/          # simulation_engine, ml_service, predictions, analytics, seed
│   │   ├── auth.py            # Token signing, verification & RBAC decorators
│   │   ├── config.py          # Environment-based config & local secret key persistence
│   │   ├── extensions.py      # SQLAlchemy + SQLite WAL pragmas
│   │   ├── models.py          # 7 relational ORM tables
│   │   └── utils.py           # Input validation & standardized JSON errors
│   ├── ml/
│   │   ├── data/              # synthetic_journeys.csv (5,000 journeys / 15,000 rows)
│   │   ├── models/            # risk_classifier.joblib, risk_regressor.joblib, metrics.json
│   │   ├── generate_dataset.py
│   │   └── train_models.py
│   ├── tests/                 # 8 pytest suites (132 whitebox, blackbox, ML & E2E tests)
│   ├── requirements.txt
│   └── run.py
├── frontend/
│   ├── src/
│   │   ├── components/        # Layout (desktop + mobile iOS tab bar), Sidebar drawer
│   │   ├── context/           # AuthContext & role hooks
│   │   ├── pages/             # 11 full views covering all 9 modules
│   │   ├── services/api.js    # Centralized authenticated API client
│   │   └── index.css          # Desktop & Apple-HIG mobile-responsive design system
│   ├── package.json
│   └── vite.config.js         # Dev proxy (/api -> http://127.0.0.1:5001)
├── vercel.json                # Multi-service Vercel deployment config
└── README.md
```

---

## 9. Installation & Local Execution

### Prerequisites
- **Python 3.10+** (Python 3.11 recommended)
- **Node.js 18+** and `npm`

### 1. Start the Backend Server (Port `5001`)
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# (Optional — dataset & trained models are already committed in backend/ml/)
python -m ml.generate_dataset --journeys 5000 --seed 42
python -m ml.train_models

# Launch Flask API + background IoT simulator (auto-seeds 5 demo shipments on first run)
python run.py
```

### 2. Start the Frontend Application (Port `5173`)
In a second terminal:
```bash
cd frontend
npm install
npm run dev
```
Open **http://localhost:5173** in your browser (desktop or mobile viewport).

### Default Demo Accounts

| Role | Username | Password | Permissions |
|---|---|---|---|
| **Administrator** | `admin` | `Admin@1234` | Full access: create/edit product profiles, delete shipments, run all simulations & reports |
| **Operator** | `operator` | `Operator@1234` | Create/monitor shipments, run simulations, ML analysis, What-If, comparisons & PDF downloads |

---

## 10. Tutor Presentation Walkthrough (End-to-End Demo)

Follow this 5-minute sequence during evaluation to demonstrate every requirement end-to-end:

1. **Login & Dashboard:** Sign in as `admin` (`Admin@1234`) → showcase live KPI cards, risk distribution chart, status chart, and seeded fleet activity across all 5 categories.
2. **Create Shipment:** Open **Create Shipment**, pick *Cold-Chain Pharma 2–8 °C*, select *Hyderabad, IN → Bengaluru, IN*, and save (auto-generates unique `SHP-PHAR-XXXXXX`).
3. **Start Virtual IoT Journey:** On **Live Monitoring**, select `CRITICAL` mode and click **Start Virtual Journey** → watch live temperature/humidity charts update every 2 seconds and the truck marker move along the Leaflet map. Test **Pause**, **Resume**, and **Stop/Complete**.
4. **Harmful Exposure Alerts:** Switch to **Exposure Alerts** → inspect duration-aware `Medium` / `High` / `Critical` alerts generated with peak values, thresholds, and episode durations.
5. **ML Risk & Explainable AI:** Open **ML Risk Analysis** → display held-out model metrics (`94.5%` accuracy, `R² = 0.986`), global permutation importance, and exact Saabas local feature contribution bars for the new shipment.
6. **What-If Simulator:** Open **What-If Simulator** → drag temperature/exposure sliders to compare original vs. simulated risk scores in real time, save a scenario, and confirm original telemetry remains untouched.
7. **Multi-Shipment Comparison:** Open **Shipment Comparison** → select 2+ shipments to compare metrics side-by-side and inspect automated safest-journey identification + cross-category warnings.
8. **Download PDF Condition Report:** Open **Journey Reports** → click **Download PDF** to generate and inspect the ReportLab audit document containing route metadata, thresholds, ML score, XAI factors, and alerts.

---

## 11. Testing, Security & Verification Summary

- **Backend Automated Test Suite (132 / 132 Passing):**
  ```bash
  cd backend && .venv/bin/pytest tests/ -v
  ```
  Covers authentication & RBAC security (`test_auth_rbac.py`), shipment CRUD & simulator state machine (`test_shipments_simulator.py`), exposure logic & genuine ML/XAI mathematical identity (`test_exposure_ml.py`), What-If immutability, multi-shipment comparison & ReportLab PDF generation (`test_whatif_compare_reports.py`), end-to-end workflows (`test_e2e_scenarios.py`), and adversarial boundary hardening (`test_tier5_adversarial_hardening.py`).
- **Frontend Lint & Build:** `oxlint` passes with **0 warnings / 0 errors** across 21 files; `vite build` builds cleanly.
- **Security Controls:** Password hashing via Werkzeug `scrypt`, environment-driven `SECRET_KEY` (never hardcoded), server-side token revocation on logout, strict RBAC (`@admin_required`), and privilege-escalation prevention on registration.

---

## 12. Academic Course Project Notice

This platform is an individual university course project built strictly as a **software-only AIoT prototype**. All IoT sensor telemetry (temperature, humidity, and GPS coordinates) is simulated programmatically, product profile limits are documented demonstration defaults, and Machine Learning predictions are simulated-data-based environmental quality risk estimates—not physical measurements or certified food/pharmaceutical safety assessments.
