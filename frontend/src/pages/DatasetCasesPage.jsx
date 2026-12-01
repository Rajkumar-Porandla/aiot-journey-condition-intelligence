import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { NavLink } from 'react-router-dom';
import { Chart as ChartJS, CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend } from 'chart.js';
import { Bar } from 'react-chartjs-2';
import { api } from '../services/api';
import { useAuth } from '../context/useAuth';

ChartJS.register(CategoryScale, LinearScale, BarElement, Title, Tooltip, Legend);

const MAX_UPLOAD_BYTES = 10 * 1024 * 1024;

function buildInitialParams(caseDetail) {
  if (!caseDetail) return {};
  const metaMap = Object.fromEntries((caseDetail.columns_meta || []).map((c) => [c.name, c]));
  const out = {};
  for (const col of caseDetail.feature_columns || []) {
    const m = metaMap[col];
    if (!m) {
      out[col] = 0;
    } else if (m.dtype === 'numeric') {
      out[col] = m.median ?? m.mean ?? m.min ?? 0;
    } else {
      out[col] = m.top_value || (m.categories && m.categories[0]) || '';
    }
  }
  return out;
}

export default function DatasetCasesPage() {
  const { user, isAdmin } = useAuth();

  const [cases, setCases] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [activeCase, setActiveCase] = useState(null);
  const [serverlessEphemeral, setServerlessEphemeral] = useState(false);

  const [loadingList, setLoadingList] = useState(true);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [activeTab, setActiveTab] = useState('overview');
  const [banner, setBanner] = useState({ type: '', text: '' });

  // Create Case Modal state
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [newFile, setNewFile] = useState(null);
  const [creating, setCreating] = useState(false);

  // Delete Modal state
  const [showDeleteModal, setShowDeleteModal] = useState(false);
  const [deleting, setDeleting] = useState(false);

  // Training Configuration state
  const [trainTaskType, setTrainTaskType] = useState('classification');
  const [trainFeatures, setTrainFeatures] = useState([]);
  const [trainClassTarget, setTrainClassTarget] = useState('');
  const [trainRegTarget, setTrainRegTarget] = useState('');
  const [trainGroupCol, setTrainGroupCol] = useState('');
  const [trainTrees, setTrainTrees] = useState(120);
  const [trainDepth, setTrainDepth] = useState(18);
  const [trainMinLeaf, setTrainMinLeaf] = useState(2);
  const [trainTestSize, setTrainTestSize] = useState(0.2);
  const [training, setTraining] = useState(false);
  const [permView, setPermView] = useState('regressor');

  // Single Interactive Prediction state
  const [paramValues, setParamValues] = useState({});
  const [predicting, setPredicting] = useState(false);
  const [latestResult, setLatestResult] = useState(null);

  // Batch CSV Prediction state
  const [batchFile, setBatchFile] = useState(null);
  const [batchRunning, setBatchRunning] = useState(false);
  const [batchResult, setBatchResult] = useState(null);
  const [batchDownloading, setBatchDownloading] = useState(false);

  const syncFormState = useCallback((detail) => {
    if (!detail) return;
    setTrainTaskType(detail.task_type || 'classification');
    setTrainFeatures(detail.feature_columns || []);
    setTrainClassTarget(detail.class_target || '');
    setTrainRegTarget(detail.reg_target || '');
    setTrainGroupCol(detail.group_column || '');
    const hp = detail.hyperparameters || {};
    setTrainTrees(hp.n_estimators ?? 120);
    setTrainDepth(hp.max_depth ?? 18);
    setTrainMinLeaf(hp.min_samples_leaf ?? 2);
    setTrainTestSize(hp.test_size ?? 0.2);
    setParamValues(buildInitialParams(detail));
    setLatestResult(detail.recent_predictions?.[0] || null);
    setBatchResult(null);
    setBatchFile(null);
  }, []);

  const loadCasesList = useCallback(async (preferId = null) => {
    try {
      const res = await api.getCases();
      const list = res.cases || [];
      setCases(list);
      setServerlessEphemeral(Boolean(res.serverless_ephemeral));
      if (preferId) {
        setSelectedId(preferId);
      } else if (list.length > 0) {
        setSelectedId((prev) => (prev && list.some((c) => c.id === prev) ? prev : list[0].id));
      }
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Failed to load dataset cases.' });
    } finally {
      setLoadingList(false);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    api.getCases()
      .then((res) => {
        if (cancelled) return;
        const list = res.cases || [];
        setCases(list);
        setServerlessEphemeral(Boolean(res.serverless_ephemeral));
        if (list.length > 0) {
          setSelectedId((prev) => (prev && list.some((c) => c.id === prev) ? prev : list[0].id));
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setBanner({ type: 'error', text: err.message || 'Failed to load dataset cases.' });
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingList(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!selectedId) return undefined;
    let cancelled = false;
    api.getCase(selectedId)
      .then((res) => {
        if (cancelled) return;
        setActiveCase(res.case);
        syncFormState(res.case);
      })
      .catch((err) => {
        if (!cancelled) {
          setBanner({ type: 'error', text: err.message || 'Failed to load case details.' });
        }
      })
      .finally(() => {
        if (!cancelled) setLoadingDetail(false);
      });
    return () => {
      cancelled = true;
    };
  }, [selectedId, syncFormState]);

  const colMetaMap = useMemo(() => {
    const map = {};
    for (const c of activeCase?.columns_meta || []) {
      map[c.name] = c;
    }
    return map;
  }, [activeCase]);

  const canDeleteActive = Boolean(
    activeCase && !activeCase.is_default && user && (isAdmin || activeCase.created_by_id === user.id)
  );

  // ---------------- Handlers ----------------
  const handleCreateCase = async (e) => {
    e.preventDefault();
    setBanner({ type: '', text: '' });
    if (!newFile) {
      setBanner({ type: 'error', text: 'Please select a .csv file to upload.' });
      return;
    }
    if (!newFile.name.toLowerCase().endsWith('.csv')) {
      setBanner({ type: 'error', text: 'Only .csv files are supported.' });
      return;
    }
    if (newFile.size > MAX_UPLOAD_BYTES) {
      setBanner({ type: 'error', text: 'CSV file exceeds the 10 MB upload limit.' });
      return;
    }

    setCreating(true);
    try {
      const fd = new FormData();
      fd.append('name', newName.trim());
      fd.append('description', newDesc.trim());
      fd.append('file', newFile);
      const res = await api.createCase(fd);
      setShowCreateModal(false);
      setNewName('');
      setNewDesc('');
      setNewFile(null);
      setBanner({ type: 'success', text: res.message || 'Dataset case created. Configure parameters and train your model!' });
      await loadCasesList(res.case.id);
      setActiveCase(res.case);
      syncFormState(res.case);
      setActiveTab('train');
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Upload failed.' });
    } finally {
      setCreating(false);
    }
  };

  const handleToggleFeature = (colName) => {
    setTrainFeatures((prev) =>
      prev.includes(colName) ? prev.filter((c) => c !== colName) : [...prev, colName]
    );
  };

  const handleSelectAllFeatures = () => {
    const excluded = new Set([trainClassTarget, trainRegTarget, trainGroupCol].filter(Boolean));
    setTrainFeatures((activeCase?.columns_meta || []).map((c) => c.name).filter((n) => !excluded.has(n)));
  };

  const handleTrainModel = async (e) => {
    e.preventDefault();
    if (!activeCase || activeCase.is_default) return;
    setBanner({ type: '', text: '' });
    setTraining(true);
    try {
      const payload = {
        task_type: trainTaskType,
        feature_columns: trainFeatures,
        class_target: trainTaskType === 'classification' || trainTaskType === 'dual' ? trainClassTarget : null,
        reg_target: trainTaskType === 'regression' || trainTaskType === 'dual' ? trainRegTarget : null,
        group_column: trainGroupCol || null,
        hyperparameters: {
          n_estimators: Number(trainTrees),
          max_depth: Number(trainDepth),
          min_samples_leaf: Number(trainMinLeaf),
          test_size: Number(trainTestSize),
        },
      };
      const res = await api.trainCase(activeCase.id, payload);
      setActiveCase(res.case);
      syncFormState(res.case);
      setBanner({ type: 'success', text: res.message || 'Model trained successfully!' });
      await loadCasesList(res.case.id);
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Model training failed.' });
    } finally {
      setTraining(false);
    }
  };

  const handleRunSinglePrediction = async (e) => {
    e.preventDefault();
    if (!activeCase) return;
    setBanner({ type: '', text: '' });
    setPredicting(true);
    try {
      const res = await api.predictCase(activeCase.id, paramValues);
      setLatestResult(res.prediction);
      setActiveCase((prev) =>
        prev
          ? {
              ...prev,
              prediction_count: (prev.prediction_count || 0) + 1,
              recent_predictions: [res.prediction, ...(prev.recent_predictions || [])].slice(0, 20),
            }
          : prev
      );
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Prediction failed.' });
    } finally {
      setPredicting(false);
    }
  };

  const handleRunBatch = async (e) => {
    e.preventDefault();
    if (!activeCase || !batchFile) return;
    setBanner({ type: '', text: '' });
    setBatchRunning(true);
    try {
      const fd = new FormData();
      fd.append('file', batchFile);
      const res = await api.predictCaseBatch(activeCase.id, fd);
      setBatchResult(res.batch);
      setBanner({ type: 'success', text: `Scored ${res.batch.row_count.toLocaleString()} rows with ${res.model_version}.` });
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Batch prediction failed.' });
    } finally {
      setBatchRunning(false);
    }
  };

  const handleDownloadBatchCsv = async () => {
    if (!activeCase || !batchFile) return;
    setBatchDownloading(true);
    try {
      const fd = new FormData();
      fd.append('file', batchFile);
      await api.downloadCaseBatchCsv(activeCase.id, fd, `predictions_${activeCase.slug}.csv`);
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Failed to export batch predictions CSV.' });
    } finally {
      setBatchDownloading(false);
    }
  };

  const handleDeleteCase = async () => {
    if (!activeCase || activeCase.is_default) return;
    setDeleting(true);
    try {
      const res = await api.deleteCase(activeCase.id);
      setShowDeleteModal(false);
      setBanner({ type: 'success', text: res.message || 'Dataset case deleted.' });
      const defaultCase = cases.find((c) => c.is_default);
      await loadCasesList(defaultCase ? defaultCase.id : null);
      setActiveTab('overview');
    } catch (err) {
      setBanner({ type: 'error', text: err.message || 'Delete failed.' });
    } finally {
      setDeleting(false);
    }
  };

  // ---------------- Chart Data ----------------
  const regPerm = activeCase?.metrics?.permutation_importance?.regressor || [];
  const clfPerm = activeCase?.metrics?.permutation_importance?.classifier || [];
  const hasBothPerm = regPerm.length > 0 && clfPerm.length > 0;
  const activePermKey = hasBothPerm ? permView : regPerm.length > 0 ? 'regressor' : 'classifier';
  const permItems = activePermKey === 'regressor' ? regPerm : clfPerm;

  const permChartData = {
    labels: permItems.map((i) => i.label),
    datasets: [
      {
        label:
          activePermKey === 'regressor'
            ? 'Permutation Importance (R² drop)'
            : 'Permutation Importance (Accuracy drop)',
        data: permItems.map((i) => i.importance),
        backgroundColor: activePermKey === 'regressor' ? '#0d9488' : '#0369a1',
        borderRadius: 4,
      },
    ],
  };

  const localContribs =
    latestResult?.explanation?.score_contributions ||
    latestResult?.explanation?.class_contributions ||
    [];

  const localChartData = {
    labels: localContribs.map((c) => c.label),
    datasets: [
      {
        label: latestResult?.explanation?.score_contributions
          ? 'Local Feature Contribution (Score Points)'
          : 'Local Feature Contribution (Class Probability %)',
        data: localContribs.map((c) => c.contribution),
        backgroundColor: localContribs.map((c) => (c.contribution >= 0 ? '#ef4444' : '#22c55e')),
        borderRadius: 4,
      },
    ],
  };

  if (loadingList) {
    return <div style={{ padding: '40px', textAlign: 'center', color: '#64748b' }}>Loading dataset cases...</div>;
  }

  return (
    <div>
      {/* Header Banner */}
      <div className="card" style={{ borderLeft: '4px solid #0d9488', marginBottom: '20px' }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: '12px' }}>
          <div>
            <h2 className="card-title">Dataset &amp; Machine Learning Cases Workspace</h2>
            <p style={{ fontSize: '13px', color: '#475569', marginTop: '4px', lineHeight: '1.5' }}>
              Keep your built-in <b>Default Cold-Chain Dataset Case</b> always ready, or upload any custom CSV dataset to
              create a new case, configure its parameters &amp; target(s), train a genuine Random Forest model, and run
              interactive or batch predictions with Saabas XAI.
            </p>
          </div>
          {user ? (
            <button type="button" className="btn btn-primary" onClick={() => setShowCreateModal(true)}>
              + New Dataset Case
            </button>
          ) : (
            <NavLink to="/login" className="btn btn-primary">
              Sign In to Upload Custom Dataset
            </NavLink>
          )}
        </div>
      </div>

      {serverlessEphemeral && (
        <div className="alert-box alert-info" style={{ marginBottom: '16px' }}>
          <span>
            <b>Cloud Demo Notice:</b> The built-in <b>Default Dataset Case</b> is permanently available. Custom uploaded cases
            persist locally across restarts, while on Vercel serverless free tier they remain active for the current warm
            session.
          </span>
        </div>
      )}

      {banner.text && (
        <div
          className="alert-box"
          style={{
            backgroundColor: banner.type === 'error' ? '#fef2f2' : '#f0fdf4',
            color: banner.type === 'error' ? '#991b1b' : '#166534',
            border: `1px solid ${banner.type === 'error' ? '#fecaca' : '#bbf7d0'}`,
          }}
        >
          <span>{banner.text}</span>
          <button
            type="button"
            onClick={() => setBanner({ type: '', text: '' })}
            style={{ background: 'none', border: 'none', cursor: 'pointer', fontWeight: '700', color: 'inherit' }}
          >
            ✕
          </button>
        </div>
      )}

      {/* Case Switcher Cards */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(260px, 1fr))', gap: '14px', marginBottom: '20px' }}>
        {cases.map((c) => {
          const isSelected = c.id === selectedId;
          return (
            <button
              key={c.id}
              type="button"
              onClick={() => {
                if (c.id !== selectedId) {
                  setLoadingDetail(true);
                  setSelectedId(c.id);
                }
              }}
              style={{
                textAlign: 'left',
                padding: '16px',
                borderRadius: '12px',
                border: isSelected ? '2px solid #0d9488' : '1px solid #e2e8f0',
                backgroundColor: isSelected ? '#f0fdfa' : 'white',
                cursor: 'pointer',
                transition: 'transform 0.12s ease, border-color 0.15s ease',
              }}
            >
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: '8px' }}>
                <span style={{ fontWeight: '700', fontSize: '14px', color: '#0f172a' }}>{c.name}</span>
                {c.is_default ? (
                  <span className="badge badge-transit" style={{ fontSize: '10.5px', flexShrink: 0 }}>Default</span>
                ) : (
                  <span
                    className={`badge ${c.status === 'trained' ? 'badge-low' : c.status === 'failed' ? 'badge-high' : 'badge-medium'}`}
                    style={{ fontSize: '10.5px', flexShrink: 0 }}
                  >
                    {c.status}
                  </span>
                )}
              </div>
              <div style={{ fontSize: '12px', color: '#64748b', marginTop: '6px' }}>
                {c.row_count.toLocaleString()} rows · {c.column_count} cols · <b>{c.task_type}</b>
              </div>
              {c.status === 'trained' && (
                <div style={{ fontSize: '11.5px', color: '#0f766e', marginTop: '6px', fontWeight: '600' }}>
                  {c.headline_metrics?.accuracy != null && `Acc ${(c.headline_metrics.accuracy * 100).toFixed(1)}%`}
                  {c.headline_metrics?.accuracy != null && c.headline_metrics?.r2 != null && ' · '}
                  {c.headline_metrics?.r2 != null && `R² ${c.headline_metrics.r2.toFixed(3)}`}
                </div>
              )}
            </button>
          );
        })}
      </div>

      {/* Active Case Detail Workspace */}
      {loadingDetail || !activeCase ? (
        <div className="card" style={{ textAlign: 'center', padding: '40px', color: '#64748b' }}>
          Loading case workspace...
        </div>
      ) : (
        <div>
          {/* Workspace Tab Bar */}
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px', marginBottom: '18px', alignItems: 'center', justifyContent: 'space-between' }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: '8px' }}>
              {[
                { id: 'overview', label: '1. Dataset & Schema' },
                { id: 'train', label: activeCase.is_default ? '2. Model & Metrics' : '2. Configure & Train Model' },
                { id: 'predict', label: '3. Run Predictions (Single & Batch)' },
              ].map((t) => (
                <button
                  key={t.id}
                  type="button"
                  onClick={() => setActiveTab(t.id)}
                  className={`btn btn-sm ${activeTab === t.id ? 'btn-primary' : 'btn-secondary'}`}
                >
                  {t.label}
                </button>
              ))}
            </div>

            <div style={{ display: 'flex', gap: '8px' }}>
              <a
                href={api.getCaseDatasetUrl(activeCase.id)}
                download={activeCase.dataset_filename}
                className="btn btn-secondary btn-sm"
              >
                Download CSV
              </a>
              {canDeleteActive && (
                <button
                  type="button"
                  className="btn btn-danger btn-sm"
                  onClick={() => setShowDeleteModal(true)}
                >
                  Delete Case
                </button>
              )}
            </div>
          </div>

          {/* ================= TAB 1: OVERVIEW & SCHEMA ================= */}
          {activeTab === 'overview' && (
            <div>
              <div className="stats-grid">
                <div className="stat-card">
                  <span className="stat-label">Dataset Rows</span>
                  <span className="stat-value">{activeCase.row_count.toLocaleString()}</span>
                </div>
                <div className="stat-card">
                  <span className="stat-label">Columns / Parameters</span>
                  <span className="stat-value">{activeCase.column_count}</span>
                </div>
                <div className="stat-card">
                  <span className="stat-label">Task Mode</span>
                  <span className="stat-value" style={{ fontSize: '20px', textTransform: 'capitalize', color: '#0d9488' }}>
                    {activeCase.task_type}
                  </span>
                </div>
                <div className="stat-card">
                  <span className="stat-label">Model Status</span>
                  <span className="stat-value" style={{ fontSize: '18px', marginTop: '4px' }}>
                    <span className={`badge ${activeCase.status === 'trained' ? 'badge-low' : activeCase.status === 'failed' ? 'badge-high' : 'badge-medium'}`}>
                      {activeCase.status.toUpperCase()}
                    </span>
                  </span>
                </div>
              </div>

              {activeCase.description && (
                <div className="card" style={{ padding: '16px 20px' }}>
                  <div style={{ fontSize: '12px', fontWeight: '700', color: '#64748b', textTransform: 'uppercase' }}>Case Description</div>
                  <p style={{ fontSize: '13.5px', color: '#334155', marginTop: '4px' }}>{activeCase.description}</p>
                </div>
              )}

              {/* Column Schema Table */}
              <div className="card">
                <div className="card-header">
                  <h3 className="card-title">Detected Dataset Parameters &amp; Schema</h3>
                  {!activeCase.is_default && (
                    <button type="button" className="btn btn-primary btn-sm" onClick={() => setActiveTab('train')}>
                      Configure &amp; Train →
                    </button>
                  )}
                </div>
                <div className="table-responsive">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Column Name</th>
                        <th>Inferred Type</th>
                        <th>Role</th>
                        <th>Range / Categories</th>
                        <th>Unique</th>
                        <th>Missing</th>
                      </tr>
                    </thead>
                    <tbody>
                      {(activeCase.columns_meta || []).map((col) => {
                        let role = 'Unused';
                        if (col.name === activeCase.class_target) role = 'Class Target';
                        else if (col.name === activeCase.reg_target) role = 'Regression Target';
                        else if (col.name === activeCase.group_column) role = 'Group Split ID';
                        else if ((activeCase.feature_columns || []).includes(col.name)) role = 'Input Feature';

                        return (
                          <tr key={col.name}>
                            <td style={{ fontWeight: '600' }}>{col.name}</td>
                            <td>
                              <span className={`badge ${col.dtype === 'numeric' ? 'badge-transit' : 'badge-medium'}`}>
                                {col.dtype}
                              </span>
                            </td>
                            <td>
                              <span className={`badge ${role.includes('Target') ? 'badge-high' : role === 'Input Feature' ? 'badge-low' : 'badge-secondary'}`} style={role === 'Unused' ? { background: '#f1f5f9', color: '#64748b' } : undefined}>
                                {role}
                              </span>
                            </td>
                            <td style={{ fontSize: '12px' }}>
                              {col.dtype === 'numeric'
                                ? `${col.min} to ${col.max} (mean ${col.mean})`
                                : (col.categories || []).slice(0, 5).join(', ') + ((col.categories?.length || 0) > 5 ? '…' : '')}
                            </td>
                            <td>{col.unique_count}</td>
                            <td>{col.missing}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </div>

              {/* 10-Row Preview Table */}
              <div className="card">
                <div className="card-header">
                  <h3 className="card-title">Dataset Preview (First 10 Rows)</h3>
                </div>
                <div className="table-responsive">
                  <table className="data-table" style={{ fontSize: '12px' }}>
                    <thead>
                      <tr>
                        {(activeCase.columns_meta || []).map((col) => (
                          <th key={col.name}>{col.name}</th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {(activeCase.preview_rows || []).map((row, idx) => (
                        <tr key={idx}>
                          {(activeCase.columns_meta || []).map((col) => (
                            <td key={col.name}>{row[col.name] ?? '—'}</td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {/* ================= TAB 2: CONFIGURE & TRAIN MODEL ================= */}
          {activeTab === 'train' && (
            <div>
              {!activeCase.is_default ? (
                <div className="card">
                  <div className="card-header">
                    <div>
                      <h3 className="card-title">Configure Dataset Parameters &amp; Train Random Forest</h3>
                      <p style={{ fontSize: '12px', color: '#64748b', marginTop: '2px' }}>
                        Choose target column(s), select which input parameters feed the model, tune hyperparameters, and train.
                      </p>
                    </div>
                  </div>

                  {!user ? (
                    <div className="alert-box alert-warning">
                      <span>Please sign in to train custom dataset models.</span>
                      <NavLink to="/login" className="btn btn-primary btn-sm">Sign In</NavLink>
                    </div>
                  ) : (
                    <form onSubmit={handleTrainModel} style={{ display: 'flex', flexDirection: 'column', gap: '18px' }}>
                      <div className="form-grid">
                        <div className="form-group">
                          <label className="form-label">Task Type</label>
                          <select
                            className="form-control"
                            value={trainTaskType}
                            onChange={(e) => setTrainTaskType(e.target.value)}
                          >
                            <option value="classification">Classification (Predict Category / Class)</option>
                            <option value="regression">Regression (Predict Numeric Value)</option>
                            <option value="dual">Dual (Both Classification + Regression)</option>
                          </select>
                        </div>

                        {(trainTaskType === 'classification' || trainTaskType === 'dual') && (
                          <div className="form-group">
                            <label className="form-label">Classification Target Column *</label>
                            <select
                              className="form-control"
                              value={trainClassTarget}
                              onChange={(e) => {
                                const val = e.target.value;
                                setTrainClassTarget(val);
                                setTrainFeatures((prev) => prev.filter((c) => c !== val));
                              }}
                              required
                            >
                              <option value="">-- Select target column --</option>
                              {(activeCase.columns_meta || []).map((c) => (
                                <option key={c.name} value={c.name}>
                                  {c.name} ({c.dtype}, {c.unique_count} unique)
                                </option>
                              ))}
                            </select>
                          </div>
                        )}

                        {(trainTaskType === 'regression' || trainTaskType === 'dual') && (
                          <div className="form-group">
                            <label className="form-label">Regression Target Column (Numeric) *</label>
                            <select
                              className="form-control"
                              value={trainRegTarget}
                              onChange={(e) => {
                                const val = e.target.value;
                                setTrainRegTarget(val);
                                setTrainFeatures((prev) => prev.filter((c) => c !== val));
                              }}
                              required
                            >
                              <option value="">-- Select numeric target --</option>
                              {(activeCase.columns_meta || [])
                                .filter((c) => c.dtype === 'numeric')
                                .map((c) => (
                                  <option key={c.name} value={c.name}>
                                    {c.name} ({c.min} to {c.max})
                                  </option>
                                ))}
                            </select>
                          </div>
                        )}

                        <div className="form-group">
                          <label className="form-label">Optional Group Split Column (Prevents Leakage)</label>
                          <select
                            className="form-control"
                            value={trainGroupCol}
                            onChange={(e) => {
                              const val = e.target.value;
                              setTrainGroupCol(val);
                              setTrainFeatures((prev) => prev.filter((c) => c !== val));
                            }}
                          >
                            <option value="">None (Standard / Stratified Split)</option>
                            {(activeCase.columns_meta || []).map((c) => (
                              <option key={c.name} value={c.name}>{c.name}</option>
                            ))}
                          </select>
                        </div>
                      </div>

                      {/* Input Parameter Selection */}
                      <div>
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '8px' }}>
                          <label className="form-label" style={{ margin: 0 }}>
                            Input Feature Parameters ({trainFeatures.length} selected)
                          </label>
                          <div style={{ display: 'flex', gap: '8px' }}>
                            <button type="button" className="btn btn-secondary btn-sm" onClick={handleSelectAllFeatures}>
                              Select All Eligible
                            </button>
                            <button type="button" className="btn btn-secondary btn-sm" onClick={() => setTrainFeatures([])}>
                              Clear
                            </button>
                          </div>
                        </div>
                        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(200px, 1fr))', gap: '8px' }}>
                          {(activeCase.columns_meta || []).map((col) => {
                            const disabled =
                              col.name === trainClassTarget ||
                              col.name === trainRegTarget ||
                              col.name === trainGroupCol;
                            const checked = !disabled && trainFeatures.includes(col.name);
                            return (
                              <label
                                key={col.name}
                                style={{
                                  display: 'flex',
                                  alignItems: 'center',
                                  gap: '8px',
                                  padding: '8px 10px',
                                  borderRadius: '8px',
                                  border: checked ? '1px solid #0d9488' : '1px solid #e2e8f0',
                                  backgroundColor: disabled ? '#f8fafc' : checked ? '#f0fdfa' : 'white',
                                  opacity: disabled ? 0.55 : 1,
                                  cursor: disabled ? 'not-allowed' : 'pointer',
                                  fontSize: '12.5px',
                                }}
                              >
                                <input
                                  type="checkbox"
                                  disabled={disabled}
                                  checked={checked}
                                  onChange={() => handleToggleFeature(col.name)}
                                />
                                <span>
                                  <b>{col.name}</b> <span style={{ color: '#64748b' }}>({col.dtype})</span>
                                </span>
                              </label>
                            );
                          })}
                        </div>
                      </div>

                      {/* Hyperparameters */}
                      <div className="form-grid">
                        <div className="form-group">
                          <label className="form-label">Trees (n_estimators): {trainTrees}</label>
                          <input type="range" min="20" max="200" step="10" value={trainTrees} onChange={(e) => setTrainTrees(Number(e.target.value))} />
                        </div>
                        <div className="form-group">
                          <label className="form-label">Max Depth: {trainDepth}</label>
                          <input type="range" min="4" max="24" step="1" value={trainDepth} onChange={(e) => setTrainDepth(Number(e.target.value))} />
                        </div>
                        <div className="form-group">
                          <label className="form-label">Min Samples / Leaf: {trainMinLeaf}</label>
                          <input type="range" min="1" max="15" step="1" value={trainMinLeaf} onChange={(e) => setTrainMinLeaf(Number(e.target.value))} />
                        </div>
                        <div className="form-group">
                          <label className="form-label">Test Split: {Math.round(trainTestSize * 100)}%</label>
                          <input type="range" min="0.10" max="0.35" step="0.05" value={trainTestSize} onChange={(e) => setTrainTestSize(Number(e.target.value))} />
                        </div>
                      </div>

                      <div style={{ display: 'flex', gap: '10px', alignItems: 'center' }}>
                        <button type="submit" className="btn btn-primary" disabled={training || trainFeatures.length === 0}>
                          {training ? 'Training Random Forest Model...' : 'Train Model on This Dataset'}
                        </button>
                        {activeCase.status === 'trained' && (
                          <button type="button" className="btn btn-secondary" onClick={() => setActiveTab('predict')}>
                            Go to Predictions →
                          </button>
                        )}
                      </div>
                    </form>
                  )}
                </div>
              ) : (
                <div className="alert-box alert-info">
                  <span>
                    The <b>Default Cold-Chain Dataset Case</b> is pre-trained on 15,000 snapshots (5,000 simulated journeys)
                    using <code>GroupShuffleSplit</code> by <code>journey_id</code>. To train on custom parameters, click <b>+ New Dataset Case</b>.
                  </span>
                </div>
              )}

              {/* Evaluation Metrics (shown when trained) */}
              {activeCase.metrics && (
                <div>
                  <div className="stats-grid">
                    {activeCase.metrics.classification && (
                      <>
                        <div className="stat-card">
                          <span className="stat-label">Test Accuracy</span>
                          <span className="stat-value" style={{ color: '#16a34a' }}>
                            {(activeCase.metrics.classification.accuracy * 100).toFixed(1)}%
                          </span>
                        </div>
                        <div className="stat-card">
                          <span className="stat-label">Macro F1</span>
                          <span className="stat-value" style={{ color: '#0d9488' }}>
                            {activeCase.metrics.classification.f1_macro.toFixed(3)}
                          </span>
                        </div>
                        <div className="stat-card">
                          <span className="stat-label">Precision / Recall</span>
                          <span className="stat-value" style={{ fontSize: '20px' }}>
                            {(activeCase.metrics.classification.precision_macro * 100).toFixed(1)}% / {(activeCase.metrics.classification.recall_macro * 100).toFixed(1)}%
                          </span>
                        </div>
                      </>
                    )}
                    {activeCase.metrics.regression && (
                      <>
                        <div className="stat-card">
                          <span className="stat-label">Regression R²</span>
                          <span className="stat-value" style={{ color: '#0369a1' }}>
                            {activeCase.metrics.regression.r2.toFixed(3)}
                          </span>
                        </div>
                        <div className="stat-card">
                          <span className="stat-label">MAE / RMSE</span>
                          <span className="stat-value" style={{ fontSize: '20px' }}>
                            {activeCase.metrics.regression.mae.toFixed(2)} / {activeCase.metrics.regression.rmse.toFixed(2)}
                          </span>
                        </div>
                      </>
                    )}
                    <div className="stat-card">
                      <span className="stat-label">Train / Test Rows</span>
                      <span className="stat-value" style={{ fontSize: '20px' }}>
                        {activeCase.metrics.dataset?.train_rows?.toLocaleString()} / {activeCase.metrics.dataset?.test_rows?.toLocaleString()}
                      </span>
                    </div>
                  </div>

                  {!activeCase.is_default && (() => {
                    const posSum = permItems.reduce((acc, it) => acc + Math.max(0, it.importance), 0);
                    const top = permItems[0];
                    const topShare = posSum > 0 && top ? Math.max(0, top.importance) / posSum : 0;
                    const highAcc = (activeCase.metrics.classification?.accuracy || 0) >= 0.98;
                    const highR2 = (activeCase.metrics.regression?.r2 || 0) >= 0.995;
                    if (permItems.length >= 2 && topShare >= 0.85 && (highAcc || highR2)) {
                      return (
                        <div className="alert-box alert-warning" style={{ marginBottom: '16px' }}>
                          <span>
                            <b>Possible Target Leakage Detected:</b> <code>{top.label}</code> accounts for{' '}
                            <b>{(topShare * 100).toFixed(0)}%</b> of total permutation importance while model score is
                            near-perfect. Check whether <code>{top.label}</code> is derived from the target column (if so,
                            uncheck it from Input Features or switch to <b>Dual</b> mode).
                          </span>
                        </div>
                      );
                    }
                    return null;
                  })()}

                  {permItems.length > 0 && (
                    <div className="card">
                      <div className="card-header">
                        <div>
                          <h3 className="card-title">Global Feature Importance (Grouped Permutation on Held-Out Split)</h3>
                          <p style={{ fontSize: '12px', color: '#64748b', marginTop: '2px' }}>
                            Split: {activeCase.metrics.dataset?.split} · Version: {activeCase.model_version}
                          </p>
                        </div>
                        {hasBothPerm && (
                          <div style={{ display: 'flex', gap: '6px' }}>
                            <button
                              type="button"
                              className={`btn btn-sm ${activePermKey === 'regressor' ? 'btn-primary' : 'btn-secondary'}`}
                              onClick={() => setPermView('regressor')}
                            >
                              Regressor (R²)
                            </button>
                            <button
                              type="button"
                              className={`btn btn-sm ${activePermKey === 'classifier' ? 'btn-primary' : 'btn-secondary'}`}
                              onClick={() => setPermView('classifier')}
                            >
                              Classifier (Acc)
                            </button>
                          </div>
                        )}
                      </div>
                      <div style={{ height: '260px' }}>
                        <Bar
                          data={permChartData}
                          options={{
                            indexAxis: 'y',
                            maintainAspectRatio: false,
                            plugins: { legend: { display: false } },
                          }}
                        />
                      </div>
                    </div>
                  )}

                  {activeCase.metrics.classification?.confusion_matrix && (
                    <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: '20px' }}>
                      <div className="card" style={{ marginBottom: 0 }}>
                        <div className="card-header">
                          <h3 className="card-title">Held-Out Classification Confusion Matrix</h3>
                        </div>
                        <div className="table-responsive">
                          <table className="data-table" style={{ minWidth: '320px' }}>
                            <thead>
                              <tr>
                                <th>Actual \ Predicted</th>
                                {activeCase.metrics.classification.confusion_matrix.labels.map((lbl) => (
                                  <th key={lbl}>{lbl}</th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {activeCase.metrics.classification.confusion_matrix.matrix.map((row, rIdx) => (
                                <tr key={rIdx}>
                                  <td style={{ fontWeight: '700' }}>
                                    {activeCase.metrics.classification.confusion_matrix.labels[rIdx]}
                                  </td>
                                  {row.map((val, cIdx) => (
                                    <td
                                      key={cIdx}
                                      style={{
                                        fontWeight: rIdx === cIdx ? '700' : '400',
                                        backgroundColor: rIdx === cIdx ? '#f0fdfa' : 'transparent',
                                      }}
                                    >
                                      {val}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>

                      {activeCase.metrics.classification.per_class?.length > 0 && (
                        <div className="card" style={{ marginBottom: 0 }}>
                          <div className="card-header">
                            <h3 className="card-title">Per-Class Classification Report</h3>
                          </div>
                          <div className="table-responsive">
                            <table className="data-table" style={{ minWidth: '320px' }}>
                              <thead>
                                <tr>
                                  <th>Class</th>
                                  <th>Precision</th>
                                  <th>Recall</th>
                                  <th>F1-Score</th>
                                  <th>Support</th>
                                </tr>
                              </thead>
                              <tbody>
                                {activeCase.metrics.classification.per_class.map((row) => (
                                  <tr key={row.class}>
                                    <td style={{ fontWeight: '700' }}>{row.class}</td>
                                    <td>{(row.precision * 100).toFixed(1)}%</td>
                                    <td>{(row.recall * 100).toFixed(1)}%</td>
                                    <td style={{ fontWeight: '600', color: '#0d9488' }}>{row.f1.toFixed(3)}</td>
                                    <td>{row.support}</td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          {/* ================= TAB 3: RUN PREDICTIONS (SINGLE & BATCH) ================= */}
          {activeTab === 'predict' && (
            <div>
              {activeCase.status !== 'trained' ? (
                <div className="card" style={{ textAlign: 'center', padding: '36px' }}>
                  <p style={{ color: '#475569', marginBottom: '14px' }}>
                    This dataset case is currently <b>{activeCase.status}</b>. Configure its parameters and train the model before running predictions.
                  </p>
                  <button type="button" className="btn btn-primary" onClick={() => setActiveTab('train')}>
                    Configure &amp; Train Model →
                  </button>
                </div>
              ) : (
                <>
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(340px, 1fr))', gap: '20px', marginBottom: '20px' }}>
                    {/* Dynamic Single Prediction Parameter Form */}
                    <div className="card" style={{ marginBottom: 0 }}>
                      <div className="card-header">
                        <div>
                          <h3 className="card-title">Interactive Parameter Prediction</h3>
                          <p style={{ fontSize: '12px', color: '#64748b', marginTop: '2px' }}>
                            Controls auto-generated from <b>{activeCase.name}</b> ({(activeCase.feature_columns || []).length} parameters).
                          </p>
                        </div>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => setParamValues(buildInitialParams(activeCase))}
                        >
                          Reset Defaults
                        </button>
                      </div>

                      <form onSubmit={handleRunSinglePrediction} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
                        {(activeCase.feature_columns || []).map((col) => {
                          const meta = colMetaMap[col] || { dtype: 'numeric', min: 0, max: 100 };
                          const val = paramValues[col] ?? '';
                          if (meta.dtype === 'categorical') {
                            return (
                              <div className="form-group" key={col}>
                                <label className="form-label">{col}</label>
                                <select
                                  className="form-control"
                                  value={val}
                                  onChange={(e) => setParamValues((p) => ({ ...p, [col]: e.target.value }))}
                                >
                                  {(meta.categories || []).map((opt) => (
                                    <option key={opt} value={opt}>{opt}</option>
                                  ))}
                                </select>
                              </div>
                            );
                          }
                          const minVal = meta.min ?? 0;
                          const maxVal = meta.max != null && meta.max > minVal ? meta.max : minVal + 100;
                          const step = Number(((maxVal - minVal) / 100).toPrecision(2)) || 0.1;
                          return (
                            <div className="form-group" key={col}>
                              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                                <label className="form-label">{col}</label>
                                <input
                                  type="number"
                                  step="any"
                                  className="form-control"
                                  style={{ width: '110px', minHeight: '32px', padding: '4px 8px', fontSize: '13px' }}
                                  value={val}
                                  onChange={(e) => setParamValues((p) => ({ ...p, [col]: e.target.value }))}
                                />
                              </div>
                              <input
                                type="range"
                                min={minVal}
                                max={maxVal}
                                step={step}
                                value={Number.isFinite(Number(val)) ? Number(val) : minVal}
                                onChange={(e) => setParamValues((p) => ({ ...p, [col]: Number(e.target.value) }))}
                              />
                              <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: '11px', color: '#94a3b8' }}>
                                <span>Min: {minVal}</span>
                                <span>Median: {meta.median ?? '—'}</span>
                                <span>Max: {maxVal}</span>
                              </div>
                            </div>
                          );
                        })}

                        <button type="submit" className="btn btn-primary" disabled={predicting}>
                          {predicting ? 'Running Trained Model...' : 'Run Prediction'}
                        </button>
                      </form>
                    </div>

                    {/* Prediction Output + Saabas Explanation */}
                    <div className="card" style={{ marginBottom: 0 }}>
                      <h3 className="card-title" style={{ marginBottom: '16px' }}>Model Prediction &amp; Explainable AI</h3>

                      {latestResult ? (
                        <div>
                          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '12px', marginBottom: '16px' }}>
                            {latestResult.predicted_class != null && (
                              <div style={{ backgroundColor: '#f8fafc', padding: '14px', borderRadius: '10px', border: '1px solid #e2e8f0' }}>
                                <div className="stat-label">Predicted {activeCase.class_target || 'Class'}</div>
                                <div style={{ fontSize: '20px', fontWeight: '700', color: '#0f172a', marginTop: '4px' }}>
                                  {latestResult.predicted_class}
                                </div>
                                {latestResult.class_probabilities && (
                                  <div style={{ marginTop: '8px', display: 'flex', flexDirection: 'column', gap: '4px', fontSize: '11.5px', color: '#475569' }}>
                                    {Object.entries(latestResult.class_probabilities).map(([cls, prob]) => (
                                      <div key={cls} style={{ display: 'flex', justifyContent: 'space-between' }}>
                                        <span>{cls}</span>
                                        <b>{(prob * 100).toFixed(1)}%</b>
                                      </div>
                                    ))}
                                  </div>
                                )}
                              </div>
                            )}

                            {latestResult.predicted_score != null && (
                              <div style={{ backgroundColor: '#f0fdfa', padding: '14px', borderRadius: '10px', border: '1px solid #99f6e4' }}>
                                <div className="stat-label">Predicted {activeCase.reg_target || 'Score'}</div>
                                <div style={{ fontSize: '28px', fontWeight: '700', color: '#0d9488', marginTop: '4px' }}>
                                  {Number(latestResult.predicted_score).toFixed(2)}
                                </div>
                                {latestResult.explanation?.score_base != null && (
                                  <div style={{ fontSize: '11.5px', color: '#0f766e', marginTop: '6px' }}>
                                    Training baseline: <b>{Number(latestResult.explanation.score_base).toFixed(2)}</b>
                                  </div>
                                )}
                              </div>
                            )}
                          </div>

                          {localContribs.length > 0 && (
                            <div style={{ marginBottom: '16px' }}>
                              <h4 style={{ fontSize: '13px', fontWeight: '700', color: '#1e293b', marginBottom: '8px' }}>
                                Local Feature Contributions (Saabas Tree Path Method)
                              </h4>
                              <div style={{ height: '220px' }}>
                                <Bar
                                  data={localChartData}
                                  options={{
                                    indexAxis: 'y',
                                    maintainAspectRatio: false,
                                    plugins: { legend: { display: false } },
                                  }}
                                />
                              </div>
                            </div>
                          )}

                          {latestResult.explanation?.summary?.length > 0 && (
                            <div style={{ backgroundColor: '#f0fdfa', padding: '12px 16px', borderRadius: '8px', border: '1px solid #ccfbf1' }}>
                              <ul style={{ paddingLeft: '16px', fontSize: '12.5px', color: '#134e4a', lineHeight: '1.6' }}>
                                {latestResult.explanation.summary.map((line, i) => (
                                  <li key={i}>{line}</li>
                                ))}
                              </ul>
                            </div>
                          )}
                        </div>
                      ) : (
                        <div style={{ textAlign: 'center', padding: '40px 16px', color: '#94a3b8' }}>
                          Adjust parameters on the left and click <b>Run Prediction</b> to see live model outputs and feature explanations.
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Batch CSV Prediction Section */}
                  <div className="card">
                    <div className="card-header">
                      <div>
                        <h3 className="card-title">Batch CSV Predictions</h3>
                        <p style={{ fontSize: '12px', color: '#64748b', marginTop: '2px' }}>
                          Upload any CSV containing this case&apos;s input parameters ({(activeCase.feature_columns || []).join(', ')}) to score all rows at once and download the results.
                        </p>
                      </div>
                    </div>

                    {!user ? (
                      <div className="alert-box alert-warning">
                        <span>Please sign in to run batch CSV predictions.</span>
                        <NavLink to="/login" className="btn btn-primary btn-sm">Sign In</NavLink>
                      </div>
                    ) : (
                      <form onSubmit={handleRunBatch} style={{ display: 'flex', flexWrap: 'wrap', gap: '12px', alignItems: 'center', marginBottom: batchResult ? '16px' : 0 }}>
                        <input
                          type="file"
                          accept=".csv,text/csv"
                          className="form-control"
                          style={{ maxWidth: '340px' }}
                          onChange={(e) => {
                            setBatchFile(e.target.files?.[0] || null);
                            setBatchResult(null);
                          }}
                        />
                        <button type="submit" className="btn btn-primary btn-sm" disabled={!batchFile || batchRunning}>
                          {batchRunning ? 'Scoring CSV...' : 'Run Batch Prediction'}
                        </button>
                        {batchResult && (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={handleDownloadBatchCsv}
                            disabled={batchDownloading}
                          >
                            {batchDownloading ? 'Exporting...' : `Download Scored CSV (${batchResult.row_count} rows)`}
                          </button>
                        )}
                      </form>
                    )}

                    {batchResult && (
                      <div>
                        <div className="stats-grid" style={{ marginBottom: '14px' }}>
                          <div className="stat-card">
                            <span className="stat-label">Scored Rows</span>
                            <span className="stat-value">{batchResult.row_count.toLocaleString()}</span>
                          </div>
                          {batchResult.class_distribution && (
                            <div className="stat-card">
                              <span className="stat-label">Predicted Class Breakdown</span>
                              <div style={{ fontSize: '12.5px', color: '#0f172a', marginTop: '4px' }}>
                                {Object.entries(batchResult.class_distribution).map(([k, v]) => (
                                  <div key={k}><b>{k}:</b> {v}</div>
                                ))}
                              </div>
                            </div>
                          )}
                          {batchResult.score_stats && (
                            <div className="stat-card">
                              <span className="stat-label">Predicted Score Range</span>
                              <span className="stat-value" style={{ fontSize: '18px' }}>
                                {batchResult.score_stats.min} – {batchResult.score_stats.max} (avg {batchResult.score_stats.mean})
                              </span>
                            </div>
                          )}
                        </div>

                        <div className="table-responsive">
                          <table className="data-table" style={{ fontSize: '12px' }}>
                            <thead>
                              <tr>
                                {batchResult.columns.map((c) => (
                                  <th
                                    key={c}
                                    style={
                                      c === batchResult.predicted_class_column || c === batchResult.predicted_score_column
                                        ? { backgroundColor: '#f0fdfa', color: '#0f766e' }
                                        : undefined
                                    }
                                  >
                                    {c}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody>
                              {batchResult.preview.map((row, idx) => (
                                <tr key={idx}>
                                  {batchResult.columns.map((c) => (
                                    <td
                                      key={c}
                                      style={
                                        c === batchResult.predicted_class_column || c === batchResult.predicted_score_column
                                          ? { fontWeight: '700', color: '#0f766e' }
                                          : undefined
                                      }
                                    >
                                      {row[c] ?? '—'}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Recent Prediction History */}
                  {(activeCase.recent_predictions || []).length > 0 && (
                    <div className="card">
                      <div className="card-header">
                        <h3 className="card-title">Recent Interactive Predictions ({activeCase.recent_predictions.length})</h3>
                      </div>
                      <div className="table-responsive">
                        <table className="data-table" style={{ fontSize: '12.5px' }}>
                          <thead>
                            <tr>
                              <th>Timestamp</th>
                              <th>Predicted Class</th>
                              <th>Predicted Score</th>
                              <th>Input Parameters</th>
                            </tr>
                          </thead>
                          <tbody>
                            {activeCase.recent_predictions.slice(0, 10).map((p) => (
                              <tr key={p.id}>
                                <td>{p.created_at ? new Date(p.created_at).toLocaleString() : '—'}</td>
                                <td>{p.predicted_class ?? '—'}</td>
                                <td style={{ fontWeight: '700' }}>{p.predicted_score != null ? Number(p.predicted_score).toFixed(2) : '—'}</td>
                                <td style={{ fontSize: '11.5px', color: '#475569' }}>
                                  {Object.entries(p.input_parameters || {})
                                    .slice(0, 6)
                                    .map(([k, v]) => `${k}=${v}`)
                                    .join(', ')}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          )}
        </div>
      )}

      {/* ================= CREATE NEW DATASET CASE MODAL ================= */}
      {showCreateModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Create New Dataset Case"
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(15, 23, 42, 0.55)',
            backdropFilter: 'blur(4px)',
            zIndex: 1200,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '16px',
          }}
        >
          <div className="card" style={{ maxWidth: '520px', width: '100%', margin: 0 }}>
            <div className="card-header">
              <h3 className="card-title">Create New Dataset Case</h3>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setShowCreateModal(false)}
              >
                ✕
              </button>
            </div>
            <form onSubmit={handleCreateCase} style={{ display: 'flex', flexDirection: 'column', gap: '14px' }}>
              <div className="form-group">
                <label className="form-label">Case Name *</label>
                <input
                  type="text"
                  className="form-control"
                  placeholder="e.g. Custom Warehouse Sensor Dataset"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                  required
                  maxLength={120}
                />
              </div>

              <div className="form-group">
                <label className="form-label">Description</label>
                <textarea
                  className="form-control"
                  rows={2}
                  placeholder="Describe the dataset source, parameters, and what you want to predict..."
                  value={newDesc}
                  onChange={(e) => setNewDesc(e.target.value)}
                  maxLength={1000}
                />
              </div>

              <div className="form-group">
                <label className="form-label">Upload CSV File (min 20 rows, max 10 MB) *</label>
                <input
                  type="file"
                  accept=".csv,text/csv"
                  className="form-control"
                  onChange={(e) => setNewFile(e.target.files?.[0] || null)}
                  required
                />
                <span style={{ fontSize: '11.5px', color: '#64748b' }}>
                  Columns and types (numeric vs. categorical) will be auto-detected after upload.
                </span>
              </div>

              <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px', marginTop: '6px' }}>
                <button type="button" className="btn btn-secondary" onClick={() => setShowCreateModal(false)}>
                  Cancel
                </button>
                <button type="submit" className="btn btn-primary" disabled={creating}>
                  {creating ? 'Uploading & Profiling...' : 'Upload & Create Case'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ================= DELETE CONFIRMATION MODAL ================= */}
      {showDeleteModal && activeCase && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label="Delete Dataset Case"
          style={{
            position: 'fixed',
            inset: 0,
            backgroundColor: 'rgba(15, 23, 42, 0.55)',
            backdropFilter: 'blur(4px)',
            zIndex: 1200,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: '16px',
          }}
        >
          <div className="card" style={{ maxWidth: '440px', width: '100%', margin: 0 }}>
            <h3 className="card-title" style={{ marginBottom: '10px' }}>Delete Dataset Case?</h3>
            <p style={{ fontSize: '13.5px', color: '#475569', marginBottom: '18px', lineHeight: '1.5' }}>
              Permanently delete <b>{activeCase.name}</b>, its uploaded CSV, trained model artifact, and all{' '}
              <b>{activeCase.prediction_count || 0}</b> recorded predictions? This cannot be undone.
            </p>
            <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
              <button type="button" className="btn btn-secondary" onClick={() => setShowDeleteModal(false)}>
                Cancel
              </button>
              <button type="button" className="btn btn-danger" onClick={handleDeleteCase} disabled={deleting}>
                {deleting ? 'Deleting...' : 'Delete Permanently'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
