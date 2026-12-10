/* GovBot core: pure logic, no DOM (runs in the browser and in Node tests).
 *
 * The widget only DISPLAYS. It sends what the user gives, as tagged input parts, and shows the blocks that come back.
 * It never reads or changes the host app: the LLM side does the work, the host decides what to reload (see `govbot:changed`).
 *
 * - validateEnvelope   mirrors govbot/schema/*.py. tests/js/core.test.mjs runs every Python fixture through it,
 *                      so the two implementations cannot drift apart unnoticed.
 * - ChatSession        conversation state: validates every reply before it is shown.
 *
 * Transport contract:  send({ inputs: [{ type: 'text', text }] }) -> envelope   (see govbot/schema)
 *                      upload(file) -> { fileId, kind: 'image' | 'file', name }    (optional: only when the tenant allows files)
 *                      capabilities() -> { inputs: ['text', ...], maxUploadBytes }   (optional)
 */

/* ------------------------------------------------------------------ small checks */
const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const isStr = (v, min = 0, max = Infinity) => typeof v === 'string' && v.length >= min && v.length <= max;
const isNum = (v, min = -Infinity, max = Infinity) => typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max;
const isList = (v, min, max) => Array.isArray(v) && v.length >= min && v.length <= max;
const orNull = (v, fn) => v === undefined || v === null || fn(v);
const need = (cond, msg, e) => { if (!cond) e.push(msg); };

function shape(o, req, opt, p, e) {
  if (!isObj(o)) { e.push(`${p}: must be an object`); return false; }
  for (const k of req) if (!(k in o)) e.push(`${p}.${k}: required`);
  const known = new Set([...req, ...opt]);
  for (const k of Object.keys(o)) if (!known.has(k)) e.push(`${p}.${k}: unknown property`);
  return true;
}

/* ------------------------------------------------------------------ blocks */
const ERR_CODES = ['llm_unavailable', 'invalid_output', 'rate_limited', 'unauthorized', 'unsupported_input', 'internal'];
const STATES = ['thinking', 'reading_image', 'transcribing'];

const BLOCKS = {
  text: { req: ['text'], opt: [], check: (b, p, e) => need(isStr(b.text, 1, 2000), `${p}.text: 1-2000 chars`, e) },
  table: {
    req: ['columns'], opt: ['title', 'rows'],
    check(b, p, e) {
      need(orNull(b.title, v => isStr(v, 0, 200)), `${p}.title: too long`, e);
      if (!isList(b.columns, 1, 12) || !b.columns.every(c => isStr(c, 1, 100))) return e.push(`${p}.columns: 1-12 names of 1-100 chars`);
      if (b.rows === undefined) return;
      if (!isList(b.rows, 0, 100)) return e.push(`${p}.rows: max 100 rows`);
      b.rows.forEach((row, i) => {
        if (!isList(row, b.columns.length, b.columns.length)) return e.push(`${p}.rows[${i}]: must have ${b.columns.length} cells`);
        need(row.every(c => isStr(c, 0, 500)), `${p}.rows[${i}]: cells must be strings up to 500 chars`, e);
      });
    },
  },
  status: {
    req: ['state'], opt: ['text'],
    check(b, p, e) { need(STATES.includes(b.state), `${p}.state: invalid`, e); need(orNull(b.text, v => isStr(v, 0, 200)), `${p}.text: too long`, e); },
  },
  error: {
    req: ['code', 'message', 'retryable'], opt: [],
    check(b, p, e) {
      need(ERR_CODES.includes(b.code), `${p}.code: invalid`, e);
      need(isStr(b.message, 1, 300), `${p}.message: 1-300 chars`, e);
      need(typeof b.retryable === 'boolean', `${p}.retryable: boolean`, e);
    },
  },
};
export const BLOCK_NAMES = Object.keys(BLOCKS);

function validateBlock(b, p, e) {
  if (!isObj(b)) return e.push(`${p}: must be an object`);
  const spec = BLOCKS[b.type];
  if (!spec) return e.push(`${p}: unknown block type '${b.type}'`);
  if (shape(b, ['type', ...spec.req], spec.opt, p, e)) spec.check(b, p, e);
}

export function validateEnvelope(env) {
  const e = [];
  if (!shape(env, ['v', 'turn_id', 'blocks'], ['meta'], 'envelope', e)) return { ok: false, errors: e };
  need(env.v === 1, 'envelope.v: must be 1', e);
  need(isStr(env.turn_id, 1, 64), 'envelope.turn_id: 1-64 chars', e);
  if (env.meta !== undefined && shape(env.meta, [], ['confidence', 'language'], 'meta', e)) {
    need(orNull(env.meta.confidence, v => isNum(v, 0, 1)), 'meta.confidence: must be 0..1', e);
    need(orNull(env.meta.language, v => isStr(v, 0, 10)), 'meta.language: too long', e);
  }
  const blocks = isList(env.blocks, 1, 20) ? env.blocks : (e.push('envelope.blocks: 1-20 blocks'), []);
  blocks.forEach((b, i) => validateBlock(b, `blocks[${i}]`, e));
  return { ok: e.length === 0, errors: e };
}

/* ------------------------------------------------------------------ local envelopes */
let counter = 0;
const localId = () => `local_${Date.now().toString(36)}_${++counter}`;
export const textEnvelope = text => ({ v: 1, turn_id: localId(), blocks: [{ type: 'text', text }], meta: {} });
export const errorEnvelope = (code, message, retryable = false) => ({ v: 1, turn_id: localId(), blocks: [{ type: 'error', code, message, retryable }], meta: {} });
export const greetingEnvelope = () => textEnvelope('Chào đồng chí, tôi là GovBot. Đồng chí cứ nhắn nội dung cần hỗ trợ, tôi sẽ trả lời tại đây.');

/* ------------------------------------------------------------------ the conversation */
export class ChatSession {
  /** onReply(envelope) runs after every valid answer from the other side (never for local messages or errors). */
  constructor({ transport, onChange, onReply }) {
    this.transport = transport; this.onChange = onChange || (() => {}); this.onReply = onReply || (() => {});
    this.messages = []; this.busy = false; this._id = 0; this._last = null;
  }
  _push(m) { const msg = { id: ++this._id, ...m }; this.messages.push(msg); this.onChange(); return msg; }

  /** Validate a reply, then show it. Anything invalid becomes an error block. `fromServer: false` is for local messages. */
  receive(raw, { fromServer = true } = {}) {
    const check = validateEnvelope(raw);
    if (!check.ok) {
      console.warn('[GovBot] response rejected:', check.errors);
      return this._push({ role: 'bot', env: errorEnvelope('invalid_output', 'GovBot trả lời chưa đúng định dạng nên tôi không hiển thị. Đồng chí thử diễn đạt lại nhé.', true) });
    }
    const msg = this._push({ role: 'bot', env: raw });
    if (fromServer && !raw.blocks.some(b => b.type === 'error')) this.onReply(raw);
    return msg;
  }
  async _ask(inputs) {
    this._last = inputs; this.busy = true; this.onChange();
    try { const raw = await this.transport.send({ inputs }); this.busy = false; this.receive(raw); }
    catch (err) {
      console.warn('[GovBot] transport failed:', err);
      this.busy = false;
      this._push({ role: 'bot', env: errorEnvelope('llm_unavailable', 'GovBot tạm thời chưa trả lời được. Đồng chí thử lại sau ít phút.', true) });
    }
    this.busy = false; this.onChange();
  }

  /** Everything the user gives goes out as tagged parts: { type: 'text', text } and, for files, { type: 'image' | 'file', fileId }
   *  (each file is uploaded first; the chat request never carries the bytes). Voice will get its own tag later. */
  async send(text, files = []) {
    const t = (text || '').trim();
    if ((!t && !files.length) || this.busy) return;
    this._push({ role: 'user', text: t, files: files.map(f => String(f.name || 'tệp')) });
    const parts = [];
    if (files.length) {
      this.busy = true; this.onChange();
      try {
        if (typeof this.transport.upload !== 'function') throw new Error('Ứng dụng này chưa bật tính năng gửi ảnh/tệp.');
        for (const f of files) { const up = await this.transport.upload(f); parts.push({ type: up.kind, fileId: up.fileId }); }
      } catch (err) {
        console.warn('[GovBot] upload failed:', err);
        this.busy = false;
        this._push({ role: 'bot', env: errorEnvelope('unsupported_input', String((err && err.message) || 'Không tải được tệp lên.').slice(0, 300), false) });
        return;
      }
    }
    if (t) parts.push({ type: 'text', text: t });
    return this._ask(parts);
  }
  retry() { return this._last && !this.busy ? this._ask(this._last) : undefined; }
}
