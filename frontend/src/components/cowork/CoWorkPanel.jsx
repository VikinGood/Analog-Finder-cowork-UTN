// Co-Work Panel: role switcher, map multi-selection chips, intent box, quick-actions,
// campaign shortlist (read-only), HITL diff approval, audit table, and 503 lock.
// Zero Blind Buttons: every mutation goes through POST /cowork/intent -> POST /cowork/approve.
// AI use disclosure: portions generated with AI (Gemini); reviewed by the team.
import React, { useCallback, useEffect, useState } from 'react';
import {
  BridgeError,
  DEFAULT_CAMPAIGN_ID,
  DEMO_USERS,
  VALID_VIEWS,
  applyJsonPatchToCampaign,
  buildQuickActionPayload,
  fetchCampaign,
  fetchHealth,
  isBridgeOperational,
  isMotivoRequiredError,
  sendApprove,
  sendIntent,
} from '../../lib/coworkApi.mjs';
import HitlDiffCard from './HitlDiffCard.jsx';
import AuditTable from './AuditTable.jsx';
import SkeletonNotice from './SkeletonNotice.jsx';

export default function CoWorkPanel({
  selectedIds,
  onRemoveSelectedId,
  onAddSelectedId,
  onClearSelectedIds,
  selectionMode,
  onToggleSelectionMode,
  picked,
  activePresetKey,
  activeTargetId,
  availableTargets,
  onSwitchPreset,
  onCampaignStateChange,
  onHealthChange,
  onClose,
}) {
  const [health, setHealth] = useState(null);
  const [healthLoading, setHealthLoading] = useState(true);
  const [serviceUnavailable, setServiceUnavailable] = useState(false);
  const [serviceError, setServiceError] = useState(null);

  const [actor, setActor] = useState({ role: 'analista', user: DEMO_USERS.analista });

  const [campaignIdInput, setCampaignIdInput] = useState(DEFAULT_CAMPAIGN_ID);
  const [activeCampaignId, setActiveCampaignId] = useState(DEFAULT_CAMPAIGN_ID);
  const [campaignState, setCampaignState] = useState(null);
  const [campaignLoading, setCampaignLoading] = useState(false);
  const [campaignError, setCampaignError] = useState(null);

  const [currentView, setCurrentView] = useState('mapa_candidatos');
  const [humanIntent, setHumanIntent] = useState('');

  // Inline parameter drawers for quick-actions and 422 recovery
  const [activeParamBox, setActiveParamBox] = useState(null); // 'exclude' | 'slope' | 'interpret' | null
  const [motivoInput, setMotivoInput] = useState('');
  const [pendingMotivoRetry, setPendingMotivoRetry] = useState(null);
  const [maxSlopeInput, setMaxSlopeInput] = useState('15');
  const [targetIdInput, setTargetIdInput] = useState(activeTargetId || '');

  const [intentLoading, setIntentLoading] = useState(false);
  const [intentError, setIntentError] = useState(null);
  const [lastResponse, setLastResponse] = useState(null);

  const [approveLoading, setApproveLoading] = useState(false);
  const [approveNotice, setApproveNotice] = useState(null);
  const [toast, setToast] = useState(null);

  useEffect(() => {
    if (activeTargetId) setTargetIdInput(activeTargetId);
  }, [activeTargetId]);

  useEffect(() => {
    if (!toast) return undefined;
    const t = setTimeout(() => setToast(null), 6500);
    return () => clearTimeout(t);
  }, [toast]);

  const showToast = useCallback((type, message) => {
    setToast({ type, message });
  }, []);

  const markUnavailable = useCallback(
    (detail) => {
      setServiceUnavailable(true);
      setServiceError(detail || 'Puente o servidor MCP no disponible (503). No se puede operar.');
      onHealthChange?.({ operational: false, checking: false });
    },
    [onHealthChange]
  );

  const loadCampaign = useCallback(
    async (cid) => {
      const cleanId = String(cid || '').trim();
      if (!cleanId) return;
      setCampaignLoading(true);
      setCampaignError(null);
      try {
        const data = await fetchCampaign(cleanId);
        setActiveCampaignId(cleanId);
        setCampaignState(data);
        onCampaignStateChange?.(data);
      } catch (err) {
        if (err instanceof BridgeError && err.isServiceUnavailable) {
          markUnavailable(err.detail);
        } else if (err instanceof BridgeError && err.status === 404) {
          setActiveCampaignId(cleanId);
          setCampaignState(null);
          onCampaignStateChange?.(null);
          setCampaignError(`Campaña "${cleanId}" no encontrada (404): ${err.detail}`);
        } else {
          setCampaignError(err?.detail || err?.message || 'Error cargando la campaña');
        }
      } finally {
        setCampaignLoading(false);
      }
    },
    [markUnavailable, onCampaignStateChange]
  );

  const checkHealth = useCallback(
    async (cidToLoad = activeCampaignId) => {
      setHealthLoading(true);
      onHealthChange?.({ operational: false, checking: true });
      try {
        const h = await fetchHealth();
        setHealth(h);
        if (isBridgeOperational(h)) {
          setServiceUnavailable(false);
          setServiceError(null);
          onHealthChange?.({ operational: true, checking: false });
          await loadCampaign(cidToLoad);
        } else {
          const reason = !h.mcp_enabled
            ? 'MCP deshabilitado (MCP_ENABLED=false): no se puede operar (503).'
            : 'El puente no alcanza al servidor MCP (mcp_reachable=false): no se puede operar (503).';
          markUnavailable(reason);
        }
      } catch (err) {
        setHealth(null);
        markUnavailable(err?.detail || 'Puente Co-Work inaccesible (503).');
      } finally {
        setHealthLoading(false);
      }
    },
    [activeCampaignId, loadCampaign, markUnavailable, onHealthChange]
  );

  useEffect(() => {
    checkHealth(DEFAULT_CAMPAIGN_ID);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const handleRoleSwitch = (role) => {
    setActor({ role, user: DEMO_USERS[role] });
    setApproveNotice(null);
  };

  const submitIntentRequest = async ({ selected_ids, current_view, human_intent, constraints }) => {
    if (serviceUnavailable) return;
    setIntentLoading(true);
    setIntentError(null);
    setApproveNotice(null);
    setPendingMotivoRetry(null);

    try {
      const res = await sendIntent({
        selected_ids,
        current_view,
        human_intent,
        constraints,
        actor,
      });
      setLastResponse(res);
      setActiveParamBox(null);
    } catch (err) {
      if (err instanceof BridgeError && err.isServiceUnavailable) {
        markUnavailable(err.detail);
      } else if (err instanceof BridgeError && err.status === 422) {
        setIntentError(err.detail);
        if (isMotivoRequiredError(err.detail)) {
          setPendingMotivoRetry({ selected_ids, current_view, human_intent, constraints });
          setActiveParamBox('exclude');
        }
      } else {
        setIntentError(err?.detail || err?.message || 'Error al enviar la intención al puente.');
      }
    } finally {
      setIntentLoading(false);
    }
  };

  const handleQuickAction = (actionId) => {
    setIntentError(null);
    setPendingMotivoRetry(null);

    if (actionId === 'exclude') {
      setActiveParamBox((prev) => (prev === 'exclude' ? null : 'exclude'));
      return;
    }
    if (actionId === 'slope') {
      setActiveParamBox((prev) => (prev === 'slope' ? null : 'slope'));
      return;
    }
    if (actionId === 'interpret') {
      setActiveParamBox((prev) => (prev === 'interpret' ? null : 'interpret'));
      return;
    }

    const built = buildQuickActionPayload(actionId, { campaignId: activeCampaignId });
    setHumanIntent(built.human_intent);
    setCurrentView(built.current_view);
    submitIntentRequest({
      selected_ids: selectedIds,
      ...built,
    });
  };

  const handleConfirmExclude = (e) => {
    e.preventDefault();
    const motivo = motivoInput.trim();
    if (!motivo) {
      setIntentError('Ingresá un motivo obligatorio para excluir las celdas.');
      return;
    }
    if (pendingMotivoRetry) {
      submitIntentRequest({
        ...pendingMotivoRetry,
        constraints: { ...pendingMotivoRetry.constraints, motivo },
      });
      return;
    }
    const built = buildQuickActionPayload('exclude', { campaignId: activeCampaignId, motivo });
    setHumanIntent(built.human_intent);
    setCurrentView(built.current_view);
    submitIntentRequest({
      selected_ids: selectedIds,
      ...built,
    });
  };

  const handleConfirmSlope = (e) => {
    e.preventDefault();
    const n = Number(maxSlopeInput);
    if (!Number.isFinite(n)) {
      setIntentError('Ingresá un valor numérico válido en grados (0 a 45).');
      return;
    }
    const built = buildQuickActionPayload('slope', { campaignId: activeCampaignId, maxSlopeDeg: n });
    setHumanIntent(built.human_intent);
    setCurrentView(built.current_view);
    submitIntentRequest({
      selected_ids: selectedIds,
      ...built,
    });
  };

  const handleConfirmInterpret = (e) => {
    e.preventDefault();
    const effectiveIds =
      selectedIds.length > 0
        ? selectedIds
        : picked?.row?.feature?.properties?.cell_id
          ? [picked.row.feature.properties.cell_id]
          : [];
    const built = buildQuickActionPayload('interpret', { targetId: targetIdInput });
    setHumanIntent(built.human_intent);
    setCurrentView(built.current_view);
    submitIntentRequest({
      selected_ids: effectiveIds,
      ...built,
    });
  };

  const handleFreeTextSubmit = (e) => {
    e.preventDefault();
    const text = humanIntent.trim();
    if (!text) {
      setIntentError('Escribí una intención o elegí una acción rápida.');
      return;
    }
    const constraints = {};
    if (activeCampaignId) constraints.campaign_id = activeCampaignId;
    if (currentView === 'ficha_sitio' || currentView === 'catalogo') {
      if (targetIdInput) constraints.target_id = targetIdInput;
    }
    submitIntentRequest({
      selected_ids: selectedIds,
      current_view: currentView,
      human_intent: text,
      constraints,
    });
  };

  const handleDecision = async (approved) => {
    const proposal = lastResponse?.proposal;
    if (!proposal?.proposal_id || serviceUnavailable) return;

    setApproveLoading(true);
    setApproveNotice(null);

    try {
      const result = await sendApprove({
        proposal_id: proposal.proposal_id,
        approved,
        reviewed_by: actor.user,
        role: actor.role,
      });

      if (result.status === 'COMMITTED') {
        const patches = Array.isArray(result.json_patch) ? result.json_patch : [];
        setCampaignState((prev) => {
          const next = applyJsonPatchToCampaign(prev, patches, { addedBy: proposal.proposed_by });
          onCampaignStateChange?.(next);
          return next;
        });
        setLastResponse(null);
        showToast(
          'success',
          `Propuesta ${result.proposal_id} aprobada y aplicada (${patches.length} cambio(s)).`
        );
        // Refresh read-only state from bridge to stay synced with PostgreSQL.
        loadCampaign(activeCampaignId);
      } else if (result.status === 'CANCELLED_BY_HUMAN') {
        setLastResponse(null);
        showToast('info', `Propuesta ${result.proposal_id} rechazada: ${result.reason || 'cancelada por el líder'}.`);
      } else if (result.status === 'EXPIRED') {
        setLastResponse(null);
        showToast('warn', `Propuesta ${result.proposal_id} vencida: ${result.reason || 'superó los 30 minutos'}.`);
      } else if (result.status === 'STALE') {
        setLastResponse(null);
        showToast('warn', `Propuesta ${result.proposal_id} desactualizada (STALE): ${result.reason || 'la versión base cambió'}.`);
        loadCampaign(activeCampaignId);
      } else if (result.status === 'AWAITING_HUMAN_APPROVAL') {
        // Authorization/self-approval block: keep proposal alive and show exact reason.
        setApproveNotice({
          type: 'error',
          message: `No aprobada: ${result.reason || 'requiere aprobación de un líder distinto al proponente.'}`,
        });
      }
    } catch (err) {
      if (err instanceof BridgeError && err.isServiceUnavailable) {
        markUnavailable(err.detail);
      } else {
        setApproveNotice({
          type: 'error',
          message: err?.detail || err?.message || 'Error al procesar la aprobación.',
        });
      }
    } finally {
      setApproveLoading(false);
    }
  };

  const disabled = serviceUnavailable || healthLoading;
  const pickedCellId = picked?.row?.feature?.properties?.cell_id || null;
  const campaignItems = Array.isArray(campaignState?.items) ? campaignState.items : [];
  const shortlistedCount = campaignItems.filter((i) => i.status === 'shortlisted').length;
  const maxSlopeFilter = campaignState?.profile?.hard_filters?.max_slope_deg;
  const llmPrimary = health?.llm?.primary || 'determinista';

  return (
    <aside className="cowork-panel" aria-label="Panel Co-Work">
      <header className="cw-header">
        <div>
          <p className="eyebrow">Analog Finder Co-Work</p>
          <h2>Panel de colaboración HITL</h2>
        </div>
        <div className="cw-header-right">
          <span
            className={`cw-status-dot ${healthLoading ? 'checking' : serviceUnavailable ? 'down' : 'up'}`}
            title={serviceUnavailable ? serviceError || 'Puente/MCP no disponible' : `Puente OK · LLM: ${llmPrimary}`}
          >
            {healthLoading ? 'Verificando…' : serviceUnavailable ? '503 Caído' : `Conectado · ${llmPrimary}`}
          </span>
          <button
            type="button"
            className="icon-btn"
            onClick={() => checkHealth(activeCampaignId)}
            title="Reverificar conexión con el puente (/health)"
            aria-label="Reverificar puente"
          >
            ↻
          </button>
          {onClose && (
            <button type="button" className="icon-btn" onClick={onClose} aria-label="Cerrar panel Co-Work">
              ×
            </button>
          )}
        </div>
      </header>

      {serviceUnavailable && (
        <div className="cw-banner-503" role="alert">
          <strong>Servicio no disponible (503)</strong>
          <p>{serviceError || 'El puente o el servidor MCP están caídos. No se puede operar ni proponer cambios.'}</p>
          <button type="button" className="cw-btn cw-btn-small" onClick={() => checkHealth(activeCampaignId)}>
            Reintentar conexión
          </button>
        </div>
      )}

      {toast && (
        <div className={`cw-toast cw-toast-${toast.type}`} role="status">
          <span>{toast.message}</span>
          <button type="button" className="cw-toast-close" onClick={() => setToast(null)} aria-label="Cerrar aviso">
            ×
          </button>
        </div>
      )}

      {/* 1. Role bar */}
      <section className="cw-section" aria-label="Rol activo">
        <div className="cw-row-between">
          <span className="cw-label">Rol activo</span>
          <div className="segmented cw-role-switch" role="group" aria-label="Cambiar rol Co-Work">
            <button
              type="button"
              className={actor.role === 'analista' ? 'on' : ''}
              onClick={() => handleRoleSwitch('analista')}
            >
              Analista
            </button>
            <button
              type="button"
              className={actor.role === 'lider' ? 'on' : ''}
              onClick={() => handleRoleSwitch('lider')}
            >
              Líder
            </button>
          </div>
        </div>
        <div className="cw-actor-row">
          <label className="cw-inline-field">
            <span className="muted small">Usuario:</span>
            <input
              type="text"
              className="cw-input cw-input-compact"
              value={actor.user}
              onChange={(e) => setActor((prev) => ({ ...prev, user: e.target.value }))}
              aria-label="Usuario activo"
            />
          </label>
          <span className="muted small">
            {actor.role === 'lider' ? 'Puede aprobar propuestas ajenas' : 'Solo propone (no aprueba)'}
          </span>
        </div>
      </section>

      {/* 2. Campaign selector & current read-only shortlist */}
      <section className="cw-section" aria-label="Campaña activa">
        <form
          className="cw-campaign-bar"
          onSubmit={(e) => {
            e.preventDefault();
            loadCampaign(campaignIdInput);
          }}
        >
          <label className="cw-inline-field cw-grow">
            <span className="cw-label">Campaña</span>
            <input
              type="text"
              className="cw-input"
              value={campaignIdInput}
              onChange={(e) => setCampaignIdInput(e.target.value)}
              placeholder="CMP-001"
              disabled={disabled}
            />
          </label>
          <button type="submit" className="cw-btn cw-btn-small" disabled={disabled || campaignLoading}>
            {campaignLoading ? '…' : 'Cargar'}
          </button>
        </form>

        {campaignError && <p className="cw-inline-error">{campaignError}</p>}

        {campaignState?.campaign && (
          <div className="cw-campaign-box">
            <div className="cw-row-between">
              <div>
                <b>{campaignState.campaign.name || campaignState.campaign.campaign_id}</b>{' '}
                <span className="muted small">
                  ({campaignState.campaign.profile_id} · v{campaignState.campaign.version})
                </span>
              </div>
              <span className="cw-tag">
                {shortlistedCount}/10 en lista corta
                {maxSlopeFilter !== undefined ? ` · máx ${maxSlopeFilter}°` : ''}
              </span>
            </div>

            {campaignState.profile?.profile_id &&
              activePresetKey &&
              campaignState.profile.profile_id !== activePresetKey &&
              onSwitchPreset && (
                <div className="cw-profile-hint">
                  <span>
                    El mapa está en <code>{activePresetKey}</code>; esta campaña usa{' '}
                    <code>{campaignState.profile.profile_id}</code>.
                  </span>
                  <button
                    type="button"
                    className="link-btn"
                    onClick={() =>
                      onSwitchPreset(campaignState.profile.body, campaignState.profile.mission_type)
                    }
                  >
                    Ir a {campaignState.profile.profile_id}
                  </button>
                </div>
              )}

            {campaignItems.length === 0 ? (
              <p className="muted small">La lista corta está vacía. Seleccioná celdas y proponé sumarlas.</p>
            ) : (
              <ul className="cw-campaign-items">
                {campaignItems.map((it) => {
                  const isSel = selectedIds.includes(it.cell_id);
                  return (
                    <li key={it.cell_id} className={`cw-campaign-item status-${it.status}`}>
                      <button
                        type="button"
                        className={`cw-item-pick ${isSel ? 'on' : ''}`}
                        title={isSel ? 'Quitar de la selección' : 'Seleccionar para operar'}
                        onClick={() => (isSel ? onRemoveSelectedId(it.cell_id) : onAddSelectedId(it.cell_id))}
                      >
                        <code>{it.cell_id}</code>
                      </button>
                      <span className={`cw-item-status ${it.status}`}>
                        {it.status === 'shortlisted' ? 'en campaña' : 'excluida'}
                      </span>
                      {it.reason && <span className="muted small cw-item-reason">· {it.reason}</span>}
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
        )}
      </section>

      {/* 3. Multi-select chips */}
      <section className="cw-section" aria-label="Celdas seleccionadas">
        <div className="cw-row-between">
          <span className="cw-label">Celdas seleccionadas ({selectedIds.length})</span>
          <div className="cw-chip-controls">
            <button
              type="button"
              className={`cw-btn cw-btn-small ${selectionMode ? 'cw-btn-active' : ''}`}
              onClick={onToggleSelectionMode}
              aria-pressed={selectionMode}
            >
              {selectionMode ? '✓ Modo selección' : 'Modo selección'}
            </button>
            {selectedIds.length > 0 && (
              <button type="button" className="link-btn" onClick={onClearSelectedIds}>
                Limpiar
              </button>
            )}
          </div>
        </div>

        <p className="muted small">
          {selectionMode
            ? 'Hacé clic en cualquier marcador del mapa o fila del Top 10 para sumar o quitar celdas.'
            : 'Activá "Modo selección" o usá Shift/Ctrl + clic en el mapa para elegir varias celdas.'}
        </p>

        {pickedCellId && !selectedIds.includes(pickedCellId) && (
          <button
            type="button"
            className="cw-btn cw-btn-small cw-add-picked"
            onClick={() => onAddSelectedId(pickedCellId)}
          >
            + Sumar celda abierta ({pickedCellId})
          </button>
        )}

        {selectedIds.length > 0 && (
          <div className="cw-selected-chips">
            {selectedIds.map((cid) => (
              <span key={cid} className="cw-cell-chip">
                <code>{cid}</code>
                <button
                  type="button"
                  onClick={() => onRemoveSelectedId(cid)}
                  aria-label={`Quitar ${cid}`}
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
      </section>

      {/* 4. Quick-actions + Free-text intent */}
      <section className="cw-section" aria-label="Intención y acciones rápidas">
        <span className="cw-label">Acciones rápidas</span>
        <div className="cw-quick-grid">
          <button
            type="button"
            className="cw-quick-btn"
            disabled={disabled || intentLoading}
            onClick={() => handleQuickAction('add')}
          >
            Sumar a la campaña
          </button>
          <button
            type="button"
            className="cw-quick-btn"
            disabled={disabled || intentLoading}
            onClick={() => handleQuickAction('remove')}
          >
            Quitar de campaña
          </button>
          <button
            type="button"
            className={`cw-quick-btn ${activeParamBox === 'exclude' ? 'on' : ''}`}
            disabled={disabled || intentLoading}
            onClick={() => handleQuickAction('exclude')}
          >
            Excluir (con motivo)
          </button>
          <button
            type="button"
            className={`cw-quick-btn ${activeParamBox === 'slope' ? 'on' : ''}`}
            disabled={disabled || intentLoading}
            onClick={() => handleQuickAction('slope')}
          >
            Pendiente máxima
          </button>
          <button
            type="button"
            className={`cw-quick-btn ${activeParamBox === 'interpret' ? 'on' : ''}`}
            disabled={disabled || intentLoading}
            onClick={() => handleQuickAction('interpret')}
          >
            Regenerar ficha IA
          </button>
          <button
            type="button"
            className="cw-quick-btn cw-quick-audit"
            disabled={disabled || intentLoading}
            onClick={() => handleQuickAction('audit')}
          >
            Auditar / comparar
          </button>
        </div>

        {/* Inline parameter boxes */}
        {activeParamBox === 'exclude' && (
          <form className="cw-param-box" onSubmit={handleConfirmExclude}>
            <label className="field">
              <span>Motivo obligatorio de exclusión</span>
              <input
                type="text"
                className="cw-input"
                value={motivoInput}
                onChange={(e) => setMotivoInput(e.target.value)}
                placeholder="Ej.: pendiente excesiva o zona protegida"
                autoFocus
                disabled={disabled || intentLoading}
              />
            </label>
            <div className="cw-btn-row">
              <button type="submit" className="cw-btn cw-btn-primary" disabled={disabled || intentLoading}>
                {pendingMotivoRetry ? 'Completar motivo y reenviar' : 'Proponer exclusión'}
              </button>
              <button
                type="button"
                className="cw-btn cw-btn-small"
                onClick={() => {
                  setActiveParamBox(null);
                  setPendingMotivoRetry(null);
                }}
              >
                Cancelar
              </button>
            </div>
          </form>
        )}

        {activeParamBox === 'slope' && (
          <form className="cw-param-box" onSubmit={handleConfirmSlope}>
            <label className="field">
              <span>Pendiente máxima en grados (0–45°)</span>
              <input
                type="number"
                className="cw-input"
                min="0"
                max="45"
                step="0.5"
                value={maxSlopeInput}
                onChange={(e) => setMaxSlopeInput(e.target.value)}
                disabled={disabled || intentLoading}
              />
            </label>
            <div className="cw-btn-row">
              <button type="submit" className="cw-btn cw-btn-primary" disabled={disabled || intentLoading}>
                Proponer filtro ({maxSlopeInput}°)
              </button>
              <button type="button" className="cw-btn cw-btn-small" onClick={() => setActiveParamBox(null)}>
                Cancelar
              </button>
            </div>
          </form>
        )}

        {activeParamBox === 'interpret' && (
          <form className="cw-param-box" onSubmit={handleConfirmInterpret}>
            <label className="field">
              <span>Objetivo de referencia (target_id)</span>
              {availableTargets && availableTargets.length > 0 ? (
                <select
                  value={targetIdInput}
                  onChange={(e) => setTargetIdInput(e.target.value)}
                  disabled={disabled || intentLoading}
                >
                  {availableTargets.map((t) => (
                    <option key={`${t.presetKey}:${t.id}`} value={t.id}>
                      {t.name} ({t.id})
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  className="cw-input"
                  value={targetIdInput}
                  onChange={(e) => setTargetIdInput(e.target.value)}
                  placeholder="arcadia_planitia"
                  disabled={disabled || intentLoading}
                />
              )}
            </label>
            <div className="cw-btn-row">
              <button type="submit" className="cw-btn cw-btn-primary" disabled={disabled || intentLoading}>
                Proponer nueva ficha IA
              </button>
              <button type="button" className="cw-btn cw-btn-small" onClick={() => setActiveParamBox(null)}>
                Cancelar
              </button>
            </div>
          </form>
        )}

        <form className="cw-intent-form" onSubmit={handleFreeTextSubmit}>
          <div className="cw-row-between">
            <label htmlFor="cw-intent-input" className="cw-label">
              Intención libre
            </label>
            <select
              className="cw-view-select"
              aria-label="Vista actual"
              value={currentView}
              onChange={(e) => setCurrentView(e.target.value)}
              disabled={disabled || intentLoading}
            >
              {VALID_VIEWS.map((v) => (
                <option key={v.id} value={v.id}>
                  Vista: {v.label}
                </option>
              ))}
            </select>
          </div>
          <textarea
            id="cw-intent-input"
            className="cw-textarea"
            rows={2}
            value={humanIntent}
            onChange={(e) => setHumanIntent(e.target.value)}
            placeholder="Ej.: sumá estas a la campaña · compará estos candidatos, ¿qué riesgos hay?"
            disabled={disabled || intentLoading}
          />
          {intentError && (
            <div className="cw-alert cw-alert-error" role="alert">
              {intentError}
            </div>
          )}
          <button
            type="submit"
            className="cw-btn cw-btn-primary cw-btn-full"
            disabled={disabled || intentLoading}
          >
            {intentLoading ? 'Consultando al puente…' : 'Enviar intención'}
          </button>
        </form>
      </section>

      {/* 5. Discriminated response renderer */}
      {lastResponse && (
        <section className="cw-section cw-response-section" aria-label="Respuesta del puente">
          {lastResponse.ui_component === 'HITL_DIFF_CARD' && (
            <HitlDiffCard
              response={lastResponse}
              actor={actor}
              disabled={disabled}
              submitting={approveLoading}
              approveNotice={approveNotice}
              onDecision={handleDecision}
            />
          )}
          {lastResponse.ui_component === 'AUDIT_TABLE' && (
            <AuditTable response={lastResponse} />
          )}
          {lastResponse.ui_component === 'SKELETON' && (
            <SkeletonNotice response={lastResponse} />
          )}
        </section>
      )}
    </aside>
  );
}
