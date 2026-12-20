// Co-Work HTTP bridge client and pure state helpers (Zero Blind Buttons).
// AI use disclosure: portions generated with AI (Gemini); reviewed by the team.

export const VALID_VIEWS = [
  { id: 'mapa_candidatos', label: 'Mapa de candidatos' },
  { id: 'campana', label: 'Campaña' },
  { id: 'ficha_sitio', label: 'Ficha de sitio' },
  { id: 'catalogo', label: 'Catálogo' },
];

export const DEMO_USERS = {
  analista: 'analista1',
  lider: 'lider1',
};

export const DEFAULT_CAMPAIGN_ID = 'CMP-001';

export class BridgeError extends Error {
  constructor(status, detail) {
    super(detail || `Error HTTP ${status}`);
    this.name = 'BridgeError';
    this.status = status;
    this.detail = detail || `Error HTTP ${status}`;
    this.isServiceUnavailable = status === 503 || status === 502 || status === 504 || status === 0;
  }
}

export function extractErrorDetail(body, fallback) {
  if (!body) return fallback;
  if (typeof body === 'string') return body;
  if (typeof body.detail === 'string' && body.detail.trim()) return body.detail;
  if (Array.isArray(body.detail) && body.detail.length > 0) {
    return body.detail
      .map((item) => {
        if (typeof item === 'string') return item;
        const loc = Array.isArray(item.loc) ? item.loc.slice(1).join('.') : '';
        return loc ? `${loc}: ${item.msg}` : item.msg || JSON.stringify(item);
      })
      .join(' · ');
  }
  if (typeof body.error === 'string' && body.error.trim()) return body.error;
  return fallback;
}

export function isBridgeOperational(health) {
  return Boolean(health && health.mcp_enabled === true && health.mcp_reachable === true);
}

export function isMotivoRequiredError(detail) {
  return typeof detail === 'string' && /motivo/i.test(detail);
}

async function requestJson(url, options = {}, fetchImpl = fetch) {
  let response;
  try {
    response = await fetchImpl(url, options);
  } catch (err) {
    throw new BridgeError(503, `No se pudo contactar al puente Co-Work (${err?.message || 'sin conexión'})`);
  }

  let body = null;
  const text = await response.text();
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      body = text;
    }
  }

  if (!response.ok) {
    const fallback =
      response.status === 503
        ? 'Puente o servidor MCP no disponible (503)'
        : `Error ${response.status} del puente Co-Work`;
    throw new BridgeError(response.status, extractErrorDetail(body, fallback));
  }

  return body;
}

export function fetchHealth(fetchImpl = fetch) {
  return requestJson('/health', { method: 'GET' }, fetchImpl);
}

export function fetchCampaign(campaignId, fetchImpl = fetch) {
  const id = encodeURIComponent(String(campaignId || '').trim());
  return requestJson(`/cowork/campaign/${id}`, { method: 'GET' }, fetchImpl);
}

export function sendIntent({ selected_ids, current_view, human_intent, constraints, actor }, fetchImpl = fetch) {
  // Exact schema required by cowork.contracts.IntentPayload (extra="forbid").
  const body = {
    selected_ids: Array.isArray(selected_ids) ? [...selected_ids] : [],
    current_view: String(current_view || 'mapa_candidatos'),
    human_intent: String(human_intent || ''),
    constraints: constraints && typeof constraints === 'object' ? { ...constraints } : {},
    actor: {
      user: String(actor?.user || ''),
      role: String(actor?.role || 'analista'),
    },
  };
  return requestJson(
    '/cowork/intent',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    fetchImpl
  );
}

export function sendApprove({ proposal_id, approved, reviewed_by, role }, fetchImpl = fetch) {
  // Exact schema required by cowork.bridge.ApproveIn.
  const body = {
    proposal_id: String(proposal_id || ''),
    approved: Boolean(approved),
    reviewed_by: String(reviewed_by || ''),
    role: String(role || ''),
  };
  return requestJson(
    '/cowork/approve',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    },
    fetchImpl
  );
}

export function buildQuickActionPayload(
  actionId,
  { campaignId = DEFAULT_CAMPAIGN_ID, motivo = '', maxSlopeDeg = 15, targetId = '' } = {}
) {
  const cid = String(campaignId || DEFAULT_CAMPAIGN_ID).trim();
  switch (actionId) {
    case 'add':
      return {
        human_intent: 'sumá estas a la campaña',
        current_view: 'mapa_candidatos',
        constraints: { campaign_id: cid },
      };
    case 'remove':
      return {
        human_intent: 'quitá estas de la campaña',
        current_view: 'campana',
        constraints: { campaign_id: cid },
      };
    case 'exclude': {
      const cleanMotivo = String(motivo || '').trim();
      const constraints = { campaign_id: cid };
      if (cleanMotivo) constraints.motivo = cleanMotivo;
      return {
        human_intent: 'excluí estas',
        current_view: 'campana',
        constraints,
      };
    }
    case 'slope': {
      const n = Number(maxSlopeDeg);
      const validNum = Number.isFinite(n);
      const constraints = { campaign_id: cid };
      if (validNum) constraints.max_slope_deg = n;
      return {
        human_intent: validNum ? `aplicá pendiente máxima de ${n} grados` : 'aplicá pendiente máxima',
        current_view: 'campana',
        constraints,
      };
    }
    case 'interpret': {
      const tid = String(targetId || '').trim();
      return {
        human_intent: 'regenerá la interpretación',
        current_view: 'ficha_sitio',
        constraints: tid ? { target_id: tid } : {},
      };
    }
    case 'audit':
      return {
        human_intent: 'compará estos candidatos, ¿qué riesgos hay?',
        current_view: 'mapa_candidatos',
        constraints: { campaign_id: cid },
      };
    default:
      throw new Error(`Unknown quick action: ${actionId}`);
  }
}

export function applyJsonPatchToCampaign(campaignState, jsonPatch, { addedBy = null } = {}) {
  if (!campaignState || !Array.isArray(jsonPatch) || jsonPatch.length === 0) {
    return campaignState;
  }

  let items = Array.isArray(campaignState.items)
    ? campaignState.items.map((item) => ({ ...item }))
    : [];
  let profile = campaignState.profile
    ? {
        ...campaignState.profile,
        hard_filters: campaignState.profile.hard_filters
          ? { ...campaignState.profile.hard_filters }
          : undefined,
      }
    : campaignState.profile;
  const campaign = campaignState.campaign ? { ...campaignState.campaign } : campaignState.campaign;

  let campaignMutated = false;
  let profileMutated = false;

  for (const patch of jsonPatch) {
    if (!patch || typeof patch.path !== 'string') continue;
    const parts = patch.path.split('/').filter(Boolean);
    const [entity] = parts;

    if (entity === 'campaign_items' && parts.length >= 4) {
      const [, patchCampaignId, cellId, field] = parts;
      if (campaign?.campaign_id && campaign.campaign_id !== patchCampaignId) continue;

      const idx = items.findIndex((it) => it.cell_id === cellId);
      if (field === 'status') {
        if (patch.op === 'remove' || patch.value === null || patch.value === undefined) {
          if (idx >= 0) items.splice(idx, 1);
        } else if (idx >= 0) {
          items[idx] = {
            ...items[idx],
            status: patch.value,
            ...(patch.value === 'shortlisted' ? { reason: null } : {}),
          };
        } else {
          items.push({
            cell_id: cellId,
            status: patch.value,
            reason: null,
            added_by: addedBy,
          });
        }
        campaignMutated = true;
      } else if (field === 'reason') {
        if (patch.op === 'remove' || patch.value === null || patch.value === undefined) {
          if (idx >= 0) items[idx] = { ...items[idx], reason: null };
        } else if (idx >= 0) {
          items[idx] = { ...items[idx], reason: patch.value };
        } else {
          items.push({
            cell_id: cellId,
            status: 'excluded',
            reason: patch.value,
            added_by: addedBy,
          });
        }
        campaignMutated = true;
      }
    } else if (entity === 'mission_profiles' && parts.length >= 3) {
      const [, profileId, field] = parts;
      if (profile && (!profile.profile_id || profile.profile_id === profileId) && field === 'max_slope_deg') {
        profile = {
          ...profile,
          hard_filters: {
            ...(profile.hard_filters || {}),
            max_slope_deg: patch.value,
          },
        };
        profileMutated = true;
      }
    }
  }

  if (campaignMutated && campaign && typeof campaign.version === 'number') {
    campaign.version += 1;
  }
  if (profileMutated && profile && typeof profile.version === 'number') {
    profile.version += 1;
  }

  return {
    ...campaignState,
    campaign,
    profile,
    items,
  };
}

export function computeRemainingSeconds(expiresAtIso, nowMs = Date.now()) {
  if (!expiresAtIso) return 0;
  const targetMs = Date.parse(expiresAtIso);
  if (!Number.isFinite(targetMs)) return 0;
  return Math.max(0, Math.floor((targetMs - nowMs) / 1000));
}

export function formatCountdown(totalSeconds) {
  const sec = Math.max(0, Math.floor(Number(totalSeconds) || 0));
  if (sec <= 0) return 'Vencida';
  const mins = Math.floor(sec / 60);
  const rem = sec % 60;
  return `${String(mins).padStart(2, '0')}:${String(rem).padStart(2, '0')}`;
}
