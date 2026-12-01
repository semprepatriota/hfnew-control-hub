import { apiFetch, apiUrl } from '../../config/api.js';

export class TeleprompterApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

async function parse(response) {
  const type = response.headers.get('content-type') || '';
  const payload = type.includes('application/json') ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = typeof payload === 'object' ? payload?.detail : payload;
    throw new TeleprompterApiError(typeof detail === 'string' ? detail : `Falha no Teleprompter (HTTP ${response.status})`, response.status);
  }
  return payload;
}

// Resolves to { available, aiConfigured, reason }. "available" is false while
// the teleprompter backend package is not installed (404) or the plan does
// not include it (403); the page then keeps scripts on this device only.
export async function getTeleprompterBackend() {
  try {
    const health = await parse(await apiFetch(apiUrl('/api/teleprompter/health'), { cache: 'no-store', retries: 1 }));
    return { available: true, aiConfigured: Boolean(health.ai_configured), reason: '' };
  } catch (error) {
    const reason = error?.status === 403 ? 'forbidden' : error?.status === 404 ? 'not-installed' : 'offline';
    return { available: false, aiConfigured: false, reason };
  }
}

export async function syncTeleprompterScripts(scripts) {
  return parse(await apiFetch(apiUrl('/api/teleprompter/scripts/sync'), {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ scripts }),
    timeoutMs: 30000,
  }));
}

export async function generateTeleprompterScript(request) {
  return parse(await apiFetch(apiUrl('/api/teleprompter/generate'), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(request),
    timeoutMs: 120000,
  }));
}
