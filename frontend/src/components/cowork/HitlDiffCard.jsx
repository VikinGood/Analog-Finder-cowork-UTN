// HITL diff proposal card with countdown and leader-only approval controls.
// AI use disclosure: portions generated with AI (Gemini); reviewed by the team.
import React, { useEffect, useState } from 'react';
import { computeRemainingSeconds, formatCountdown } from '../../lib/coworkApi.mjs';

function renderDiffValue(val) {
  if (val === null || val === undefined) {
    return <span className="cw-null">—</span>;
  }
  if (typeof val === 'object') {
    const summary = val.analog_summary || val.non_analog_summary;
    return (
      <details className="cw-obj-details">
        <summary>{summary ? `${String(summary).slice(0, 72)}…` : 'Ver contenido JSON'}</summary>
        <pre className="cw-json">{JSON.stringify(val, null, 2)}</pre>
      </details>
    );
  }
  return <span>{String(val)}</span>;
}

export default function HitlDiffCard({
  response,
  actor,
  disabled,
  submitting,
  approveNotice,
  onDecision,
}) {
  const proposal = response?.proposal || {};
  const diffs = Array.isArray(proposal.diffs) ? proposal.diffs : [];
  const [remainingSec, setRemainingSec] = useState(() => computeRemainingSeconds(proposal.expires_at));

  useEffect(() => {
    setRemainingSec(computeRemainingSeconds(proposal.expires_at));
    if (!proposal.expires_at) return undefined;
    const timer = setInterval(() => {
      setRemainingSec(computeRemainingSeconds(proposal.expires_at));
    }, 1000);
    return () => clearInterval(timer);
  }, [proposal.expires_at, proposal.proposal_id]);

  const isExpired = remainingSec <= 0 && Boolean(proposal.expires_at);
  const isLeader = actor?.role === 'lider';
  const isSelfReview = isLeader && actor?.user === proposal.proposed_by;

  return (
    <section className="cw-card cw-diff-card" aria-label="Propuesta pendiente de aprobación humana">
      <header className="cw-card-head">
        <div>
          <span className="cw-pill cw-pill-awaiting">Pendiente de aprobación</span>
          <h3 className="cw-card-title">{proposal.proposal_id || 'Propuesta HITL'}</h3>
        </div>
        <div className={`cw-timer ${isExpired ? 'expired' : remainingSec <= 300 ? 'soon' : ''}`} title={`Vence: ${proposal.expires_at || ''}`}>
          {isExpired ? 'Vencida (EXPIRED)' : `Vence en ${formatCountdown(remainingSec)}`}
        </div>
      </header>

      {proposal.justificacion && <p className="cw-justificacion">{proposal.justificacion}</p>}

      <div className="cw-meta-row">
        <span className="cw-tag">Skill: <b>{response.skill_loaded || proposal.skill}</b></span>
        <span className="cw-tag">Tool: <code>{response.tool_called || proposal.tool}</code></span>
        <span className="cw-tag">Propuso: <b>{proposal.proposed_by}</b></span>
        <span className="cw-tag">Base v{proposal.base_version ?? 0}</span>
        {(response.provider_used || response.model_used) && (
          <span className="cw-tag">
            IA: {response.provider_used || 'determinista'}
            {response.model_used ? ` · ${response.model_used}` : ''}
          </span>
        )}
        {response.used_slm && <span className="cw-tag cw-tag-slm">SLM router</span>}
      </div>

      {response.route_reason && (
        <p className="muted small cw-route-reason">Enrutado: {response.route_reason}</p>
      )}

      {response.reasoning && (
        <details className="cw-reasoning">
          <summary>
            Razonamiento ({Array.isArray(response.llm_cells) ? response.llm_cells.length : 0} celda(s) en contexto)
          </summary>
          <p>{response.reasoning}</p>
        </details>
      )}

      <div className="cw-diff-wrap">
        <table className="cw-table">
          <thead>
            <tr>
              <th>Entidad / ID</th>
              <th>Campo</th>
              <th>Antes</th>
              <th>Después</th>
            </tr>
          </thead>
          <tbody>
            {diffs.length === 0 ? (
              <tr>
                <td colSpan={4} className="muted">Sin cambios detallados en el diff.</td>
              </tr>
            ) : (
              diffs.map((d, idx) => (
                <tr key={`${d.entity}-${d.id}-${d.field}-${idx}`}>
                  <td>
                    <div className="cw-entity">{d.entity}</div>
                    <code className="cw-id">{d.id}</code>
                  </td>
                  <td><code>{d.field}</code></td>
                  <td className="cw-before">{renderDiffValue(d.before)}</td>
                  <td className={`cw-after ${d.after === null || d.after === 'excluded' ? 'cw-after-warn' : ''}`}>
                    {renderDiffValue(d.after)}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {approveNotice && (
        <div className={`cw-alert cw-alert-${approveNotice.type || 'error'}`} role="alert">
          {approveNotice.message}
        </div>
      )}

      <footer className="cw-card-footer">
        {!isLeader ? (
          <p className="cw-waiting-msg">
            Esperando aprobación del líder. Cambiá el rol a <b>Líder</b> para aprobar o rechazar esta propuesta (el mapa y la campaña todavía no cambiaron).
          </p>
        ) : (
          <div className="cw-leader-actions">
            {isSelfReview && (
              <p className="cw-self-hint">
                Aviso: sos el mismo usuario que creó la propuesta (<b>{proposal.proposed_by}</b>). El puente rechazará la autoaprobación.
              </p>
            )}
            <div className="cw-btn-row">
              <button
                type="button"
                className="cw-btn cw-btn-approve"
                disabled={disabled || submitting}
                onClick={() => onDecision(true)}
              >
                {submitting ? 'Enviando…' : 'Aprobar'}
              </button>
              <button
                type="button"
                className="cw-btn cw-btn-reject"
                disabled={disabled || submitting}
                onClick={() => onDecision(false)}
              >
                Rechazar
              </button>
            </div>
          </div>
        )}
      </footer>
    </section>
  );
}
