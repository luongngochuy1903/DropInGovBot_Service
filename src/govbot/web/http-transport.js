/* HTTP transport: talks to the GovBot gateway. Same contract as the demo transport:  send({ inputs }) -> envelope.
 *
 *   createHttpTransport({ url: 'https://gateway.example', getToken: async () => token })
 *
 * The widget never holds the host's secret key. It asks the host app (getToken) for a short-lived token, starts a gateway
 * session, then sends one request per turn. Everything the user gives travels as tagged parts: [{ type: 'text', text }].
 * Recoverable problems are handled here:
 *   token_expired / token_invalid  -> ask the host for a new token and retry once
 *   session_not_found              -> start a new gateway session and retry once
 *   rate_limited / quota_exceeded  -> answered with an error block (not an exception), so the user sees why
 */

export class GatewayError extends Error {
  constructor(status, code, message, retryAfter) {
    super(message || code);
    this.status = status; this.code = code; this.retryAfter = retryAfter;
  }
}

const cut = (s, n) => (typeof s === 'string' && s.length > n ? s.slice(0, n) : s);

/** The gateway caps lengths: trim text parts so one long message never blocks a turn. Other tags pass through untouched. */
const slim = parts => (Array.isArray(parts) ? parts : []).map(p => (p && p.type === 'text' ? { type: 'text', text: cut(String(p.text ?? ''), 4000) } : p));

const errorEnvelope = (code, message, retryable) => ({
  v: 1, turn_id: `local_${Date.now().toString(36)}`, blocks: [{ type: 'error', code, message, retryable }], meta: { language: 'vi' },
});

export function createHttpTransport({ url, getToken, fetchImpl, locale = 'vi-VN' }) {
  if (!url || typeof getToken !== 'function') throw new Error('createHttpTransport: url and getToken are required');
  const base = String(url).replace(/\/+$/, '');
  const doFetch = fetchImpl || ((...a) => globalThis.fetch(...a));
  let token = null, sessionId = null;

  async function call(path, body) {
    let res;
    try {
      res = await doFetch(base + path, { method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` }, body: JSON.stringify(body) });
    } catch (e) { throw new GatewayError(0, 'network', 'Không kết nối được tới GovBot'); }
    let data = null;
    try { data = await res.json(); } catch { /* not JSON */ }
    if (!res.ok) {
      const e = (data && data.error) || {};
      throw new GatewayError(res.status, e.code || 'http_' + res.status, e.message, e.retryAfter);
    }
    return data;
  }

  async function ensureSession() {
    if (!token) token = await getToken();
    if (!sessionId) {
      const r = await call('/v1/session', { locale });
      sessionId = r.govbotSessionId;
    }
  }

  async function turn({ inputs }) {
    await ensureSession();
    return call('/v1/chat', { govbotSessionId: sessionId, inputs: slim(inputs) });
  }

  return {
    async send(input) {
      for (let attempt = 0; ; attempt++) {
        try {
          return await turn(input);
        } catch (e) {
          if (!(e instanceof GatewayError)) throw e;
          const stale = e.code === 'token_expired' || e.code === 'token_invalid';
          if (attempt === 0 && (stale || e.code === 'session_not_found')) {
            if (stale) token = null;
            sessionId = null;
            continue;                                              // one fresh start, then give up
          }
          if (e.code === 'rate_limited') {
            const wait = e.retryAfter ? ` Đồng chí thử lại sau ${e.retryAfter} giây.` : '';
            return errorEnvelope('rate_limited', 'Đồng chí gửi hơi nhanh.' + wait, true);
          }
          if (e.code === 'quota_exceeded') return errorEnvelope('rate_limited', 'Hôm nay GovBot đã hết lượt sử dụng. Đồng chí vui lòng quay lại vào ngày mai.', false);
          if (e.status === 401 || e.status === 403) return errorEnvelope('unauthorized', 'Phiên làm việc với GovBot không hợp lệ. Đồng chí tải lại trang giúp.', false);
          throw e;                                                 // network / server problems: ChatSession shows its generic retry message
        }
      }
    },
    reset() { token = null; sessionId = null; },
  };
}
