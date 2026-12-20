// Skeleton skill notice (unimplemented skill, read-only placeholder).
// AI use disclosure: portions generated with AI (Gemini); reviewed by the team.
import React from 'react';

export default function SkeletonNotice({ response }) {
  return (
    <section className="cw-card cw-skeleton-card" aria-label="Skill en diseño">
      <header className="cw-card-head">
        <div>
          <span className="cw-pill cw-pill-skeleton">En diseño</span>
          <h3 className="cw-card-title">Skill en diseño, no implementada</h3>
        </div>
      </header>
      <p>{response?.message || 'Esta skill está en diseño y su tool aún no está implementada.'}</p>
      <div className="cw-meta-row">
        {response?.skill_loaded && (
          <span className="cw-tag">Skill: <b>{response.skill_loaded}</b></span>
        )}
        <span className="cw-tag">Implementada: <b>no</b></span>
      </div>
      {response?.route_reason && (
        <p className="muted small cw-route-reason">Enrutado: {response.route_reason}</p>
      )}
    </section>
  );
}
