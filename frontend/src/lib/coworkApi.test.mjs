// Unit tests for Co-Work bridge API client and JSON Patch applier.
// AI use disclosure: portions generated with AI (Gemini); reviewed by the team.
import test from 'node:test';
import assert from 'node:assert/strict';
import {
  BridgeError,
  applyJsonPatchToCampaign,
  buildQuickActionPayload,
  computeRemainingSeconds,
  fetchCampaign,
  fetchHealth,
  formatCountdown,
  isBridgeOperational,
  isMotivoRequiredError,
  sendApprove,
  sendIntent,
} from './coworkApi.mjs';

const mockFetch = (status, body) => async (url, opts) => ({
  ok: status >= 200 && status < 300,
  status,
  text: async () => (body === undefined ? '' : typeof body === 'string' ? body : JSON.stringify(body)),
  _meta: { url, opts },
});

test('sendIntent sends exact IntentPayload schema without extra keys', async () => {
  let captured;
  const fakeFetch = async (url, opts) => {
    captured = { url, method: opts.method, body: JSON.parse(opts.body) };
    return { ok: true, status: 200, text: async () => JSON.stringify({ ui_component: 'AUDIT_TABLE', tabla: [] }) };
  };

  await sendIntent(
    {
      selected_ids: ['E_+11.875_+41.625'],
      current_view: 'mapa_candidatos',
      human_intent: 'sumá estas a la campaña',
      constraints: { campaign_id: 'CMP-001' },
      actor: { user: 'analista1', role: 'analista', extraField: 'ignored' },
      extraTopLevel: 'ignored',
    },
    fakeFetch
  );

  assert.equal(captured.url, '/cowork/intent');
  assert.equal(captured.method, 'POST');
  assert.deepEqual(Object.keys(captured.body).sort(), [
    'actor',
    'constraints',
    'current_view',
    'human_intent',
    'selected_ids',
  ]);
  assert.deepEqual(Object.keys(captured.body.actor).sort(), ['role', 'user']);
});

test('sendApprove sends exact ApproveIn schema without extra keys', async () => {
  let captured;
  const fakeFetch = async (url, opts) => {
    captured = { url, method: opts.method, body: JSON.parse(opts.body) };
    return { ok: true, status: 200, text: async () => JSON.stringify({ status: 'COMMITTED', proposal_id: 'HITL-1', json_patch: [] }) };
  };

  await sendApprove(
    {
      proposal_id: 'HITL-1234',
      approved: true,
      reviewed_by: 'lider1',
      role: 'lider',
      extra: 'ignored',
    },
    fakeFetch
  );

  assert.equal(captured.url, '/cowork/approve');
  assert.deepEqual(Object.keys(captured.body).sort(), ['approved', 'proposal_id', 'reviewed_by', 'role']);
});

test('503 and network errors map to BridgeError with isServiceUnavailable', async () => {
  await assert.rejects(
    () => fetchHealth(mockFetch(503, { detail: 'MCP deshabilitado' })),
    (err) => err instanceof BridgeError && err.status === 503 && err.isServiceUnavailable && err.detail === 'MCP deshabilitado'
  );

  await assert.rejects(
    () => fetchCampaign('CMP-001', async () => { throw new Error('ECONNREFUSED'); }),
    (err) => err instanceof BridgeError && err.status === 503 && err.isServiceUnavailable
  );
});

test('422 motivo error is detected for inline prompt', async () => {
  await assert.rejects(
    () =>
      sendIntent(
        {
          selected_ids: ['E_1'],
          current_view: 'campana',
          human_intent: 'excluí estas',
          constraints: { campaign_id: 'CMP-001' },
          actor: { user: 'analista1', role: 'analista' },
        },
        mockFetch(422, { detail: "excluir requiere 'motivo' (en constraints.motivo)" })
      ),
    (err) => err instanceof BridgeError && err.status === 422 && isMotivoRequiredError(err.detail)
  );
});

test('isBridgeOperational requires both mcp_enabled and mcp_reachable', () => {
  assert.equal(isBridgeOperational({ mcp_enabled: true, mcp_reachable: true }), true);
  assert.equal(isBridgeOperational({ mcp_enabled: false, mcp_reachable: true }), false);
  assert.equal(isBridgeOperational({ mcp_enabled: true, mcp_reachable: false }), false);
  assert.equal(isBridgeOperational(null), false);
});

test('quick actions produce expected intents, views, and constraints', () => {
  assert.deepEqual(buildQuickActionPayload('add', { campaignId: 'CMP-001' }), {
    human_intent: 'sumá estas a la campaña',
    current_view: 'mapa_candidatos',
    constraints: { campaign_id: 'CMP-001' },
  });
  assert.deepEqual(buildQuickActionPayload('remove', { campaignId: 'CMP-001' }), {
    human_intent: 'quitá estas de la campaña',
    current_view: 'campana',
    constraints: { campaign_id: 'CMP-001' },
  });
  assert.deepEqual(buildQuickActionPayload('exclude', { campaignId: 'CMP-001', motivo: 'pendiente excesiva' }), {
    human_intent: 'excluí estas',
    current_view: 'campana',
    constraints: { campaign_id: 'CMP-001', motivo: 'pendiente excesiva' },
  });
  assert.deepEqual(buildQuickActionPayload('slope', { campaignId: 'CMP-001', maxSlopeDeg: 15 }), {
    human_intent: 'aplicá pendiente máxima de 15 grados',
    current_view: 'campana',
    constraints: { campaign_id: 'CMP-001', max_slope_deg: 15 },
  });
  assert.deepEqual(buildQuickActionPayload('interpret', { targetId: 'arcadia_planitia' }), {
    human_intent: 'regenerá la interpretación',
    current_view: 'ficha_sitio',
    constraints: { target_id: 'arcadia_planitia' },
  });
  assert.deepEqual(buildQuickActionPayload('audit', { campaignId: 'CMP-001' }), {
    human_intent: 'compará estos candidatos, ¿qué riesgos hay?',
    current_view: 'mapa_candidatos',
    constraints: { campaign_id: 'CMP-001' },
  });
});

test('applyJsonPatchToCampaign applies add, exclude, remove, and slope filter immutably', () => {
  const initial = {
    campaign: { campaign_id: 'CMP-001', name: 'Atacama-rover', profile_id: 'mars_base', status: 'active', version: 1 },
    profile: { profile_id: 'mars_base', version: 1, hard_filters: { max_slope_deg: 12 } },
    items: [{ cell_id: 'C1', status: 'shortlisted', reason: null, added_by: 'analista1' }],
  };

  // Add C2
  const afterAdd = applyJsonPatchToCampaign(
    initial,
    [{ op: 'replace', path: '/campaign_items/CMP-001/C2/status', value: 'shortlisted' }],
    { addedBy: 'analista1' }
  );
  assert.equal(initial.items.length, 1);
  assert.equal(afterAdd.items.length, 2);
  assert.equal(afterAdd.items[1].cell_id, 'C2');
  assert.equal(afterAdd.items[1].status, 'shortlisted');
  assert.equal(afterAdd.campaign.version, 2);

  // Exclude C1 with reason
  const afterExclude = applyJsonPatchToCampaign(afterAdd, [
    { op: 'replace', path: '/campaign_items/CMP-001/C1/status', value: 'excluded' },
    { op: 'replace', path: '/campaign_items/CMP-001/C1/reason', value: 'zona protegida' },
  ]);
  const c1 = afterExclude.items.find((x) => x.cell_id === 'C1');
  assert.equal(c1.status, 'excluded');
  assert.equal(c1.reason, 'zona protegida');

  // Remove C2
  const afterRemove = applyJsonPatchToCampaign(afterExclude, [
    { op: 'remove', path: '/campaign_items/CMP-001/C2/status', value: null },
  ]);
  assert.equal(afterRemove.items.some((x) => x.cell_id === 'C2'), false);
  assert.equal(afterRemove.items.length, 1);

  // Update profile max_slope_deg
  const afterSlope = applyJsonPatchToCampaign(afterRemove, [
    { op: 'replace', path: '/mission_profiles/mars_base/max_slope_deg', value: 15 },
  ]);
  assert.equal(afterSlope.profile.hard_filters.max_slope_deg, 15);
  assert.equal(afterSlope.profile.version, 2);
});

test('countdown helpers compute remaining seconds and format MM:SS', () => {
  const now = Date.parse('2026-12-20T12:00:00Z');
  assert.equal(computeRemainingSeconds('2026-12-20T12:30:00Z', now), 1800);
  assert.equal(computeRemainingSeconds('2026-12-20T11:59:00Z', now), 0);
  assert.equal(formatCountdown(1800), '30:00');
  assert.equal(formatCountdown(65), '01:05');
  assert.equal(formatCountdown(0), 'Vencida');
});
