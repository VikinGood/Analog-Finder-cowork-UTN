// Read-only candidate audit risk table (never mutates state).
// AI use disclosure: portions generated with AI (Gemini); reviewed by the team.
import React from 'react';

export default function AuditTable({ response }) {
  const rows = Array.isArray(response?.tabla) ? response.tabla : [];

  return (
    <section className="cw-card cw-audit-card" aria-label="Tabla de auditoría de candidatos">
      <header className="cw-card-head">
        <div>
          <span className="cw-pill cw-pill-readonly">Solo lectura</span>
          <h3 className="cw-card-title">Auditoría de candidatos</h3>
        </div>
      </header>

      <div className="cw-meta-row">
        <span className="cw-tag">Skill: <b>{response.skill_loaded || 'auditar_candidatos'}</b></span>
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

      {rows.length === 0 ? (
        <p className="muted">No hay celdas seleccionadas para auditar. Elegí una o más celdas en el mapa.</p>
      ) : (
        <div className="cw-diff-wrap">
          <table className="cw-table">
            <thead>
              <tr>
                <th>Celda</th>
                <th>Pendiente</th>
                <th>Análogo</th>
                <th>Riesgos</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, idx) => {
                const risks = Array.isArray(r.riesgos) ? r.riesgos : [];
                const slopeText = typeof r.slope_mean_deg === 'number'
                  ? `${r.slope_mean_deg.toFixed(2)}°`
                  : '—';
                return (
                  <tr key={`${r.cell_id || idx}`}>
                    <td><code className="cw-id">{r.cell_id}</code></td>
                    <td>{slopeText}</td>
                    <td>
                      {r.is_known_analog ? (
                        <span className="cw-risk-badge warn">Conocido</span>
                      ) : (
                        <span className="muted">Nuevo</span>
                      )}
                    </td>
                    <td>
                      <div className="cw-risk-list">
                        {risks.map((flag, fIdx) => {
                          const ok = String(flag).toLowerCase() === 'sin marcas';
                          return (
                            <span key={fIdx} className={`cw-risk-badge ${ok ? 'ok' : 'warn'}`}>
                              {flag}
                            </span>
                          );
                        })}
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {response.sugerencia && (
        <div className="cw-suggestion" role="note">
          <b>Sugerencia:</b> {response.sugerencia}
        </div>
      )}

      {response.reasoning && (
        <details className="cw-reasoning">
          <summary>
            Razonamiento ({Array.isArray(response.llm_cells) ? response.llm_cells.length : 0} celda(s) en contexto)
          </summary>
          <p>{response.reasoning}</p>
        </details>
      )}
    </section>
  );
}
