/* GovBot core: pure logic, no DOM (runs in the browser and in Node tests).
 *
 * - validateEnvelope        mirrors govbot/schema/*.py. tests/js/core.test.mjs runs every Python fixture through it,
 *                           so the two implementations cannot drift apart unnoticed.
 * - validateAgainstForms    checks a response against the host's REAL form (unknown field keys, invalid option values).
 * - ActionExecutor          runs actions through the host adapter.
 * - ChatSession             conversation state + the confirm gate: data-changing actions only run after the user agrees.
 *
 * Host adapter contract (all methods may be async unless noted):
 *   describeForms()                  sync   -> { forms: [{ id, title, steps: [{ step, title }], fields: [{ key, label, type, required, step, options? }] }] }
 *   getValues(formId)                sync   -> { key: value }
 *   setValues(formId, values)               -> { errors?: { key: message } }
 *   goto(formId, step)                      step is 1-based
 *   focus?(formId, fieldKey)
 *   submit(formId)                          -> { ok: boolean, errors?: [{ field_key, step?, message }] }
 *   navigate?(screen)
 *   getContext?()                    sync   -> { screen, form_id, step, editable, role }
 *   isActive?()                      sync   -> boolean (hide the widget when false, e.g. logged out)
 *
 * Transport contract:  send({ text?, event?, context }) -> envelope   (see govbot/schema)
 */

/* ------------------------------------------------------------------ small checks */
const KEY = /^[A-Za-z][A-Za-z0-9_.\-]{0,63}$/;
const HTTPS = /^https:\/\/\S+$/;
const isObj = v => v !== null && typeof v === 'object' && !Array.isArray(v);
const isStr = (v, min = 0, max = Infinity) => typeof v === 'string' && v.length >= min && v.length <= max;
const isKey = v => typeof v === 'string' && KEY.test(v);
const isNum = (v, min = -Infinity, max = Infinity) => typeof v === 'number' && Number.isFinite(v) && v >= min && v <= max;
const isInt = (v, min) => Number.isInteger(v) && v >= min;
const isList = (v, min, max) => Array.isArray(v) && v.length >= min && v.length <= max;
const isValue = v => isStr(v, 0, 2000) || (isList(v, 0, 50) && v.every(x => isStr(x, 0, 500)));
const orNull = (v, fn) => v === undefined || v === null || fn(v);
const need = (cond, msg, e) => { if (!cond) e.push(msg); };

function shape(o, req, opt, p, e) {
  if (!isObj(o)) { e.push(`${p}: must be an object`); return false; }
  for (const k of req) if (!(k in o)) e.push(`${p}.${k}: required`);
  const known = new Set([...req, ...opt]);
  for (const k of Object.keys(o)) if (!known.has(k)) e.push(`${p}.${k}: unknown property`);
  return true;
}
function option(o, p, e) {
  if (!shape(o, ['value', 'label'], [], p, e)) return;
  need(isStr(o.value, 1, 200), `${p}.value: 1-200 chars`, e);
  need(isStr(o.label, 1, 200), `${p}.label: 1-200 chars`, e);
}

/* ------------------------------------------------------------------ blocks */
const INPUTS = ['text', 'textarea', 'select', 'radio', 'multi', 'date', 'month', 'time', 'check'];
const SOURCES = ['text', 'image', 'voice', 'context'];
const ERR_CODES = ['llm_unavailable', 'invalid_output', 'rate_limited', 'unauthorized', 'unsupported_input', 'internal'];
const STATES = ['thinking', 'reading_image', 'transcribing'];

const BLOCKS = {
  text: { req: ['text'], opt: [], check: (b, p, e) => need(isStr(b.text, 1, 2000), `${p}.text: 1-2000 chars`, e) },
  field_proposal: {
    req: ['form_id', 'items'], opt: [],
    check(b, p, e) {
      need(isKey(b.form_id), `${p}.form_id: invalid`, e);
      if (!isList(b.items, 1, 50)) return e.push(`${p}.items: 1-50 items`);
      b.items.forEach((it, i) => {
        const q = `${p}.items[${i}]`;
        if (!shape(it, ['field_key', 'value', 'confidence', 'source'], ['label'], q, e)) return;
        need(isKey(it.field_key), `${q}.field_key: invalid`, e);
        need(isValue(it.value), `${q}.value: invalid`, e);
        need(isNum(it.confidence, 0, 1), `${q}.confidence: must be 0..1`, e);
        need(SOURCES.includes(it.source), `${q}.source: invalid`, e);
        need(orNull(it.label, v => isStr(v, 0, 200)), `${q}.label: too long`, e);
      });
    },
  },
  question: {
    req: ['form_id', 'field_key', 'prompt', 'input'], opt: ['options', 'suggestions'],
    check(b, p, e) {
      need(isKey(b.form_id), `${p}.form_id: invalid`, e);
      need(isKey(b.field_key), `${p}.field_key: invalid`, e);
      need(isStr(b.prompt, 1, 500), `${p}.prompt: 1-500 chars`, e);
      need(INPUTS.includes(b.input), `${p}.input: invalid`, e);
      if (b.options !== undefined) { if (isList(b.options, 0, 100)) b.options.forEach((o, i) => option(o, `${p}.options[${i}]`, e)); else e.push(`${p}.options: max 100`); }
      need(b.suggestions === undefined || (isList(b.suggestions, 0, 6) && b.suggestions.every(s => isStr(s))), `${p}.suggestions: max 6 strings`, e);
      if (['select', 'radio', 'multi'].includes(b.input)) need(Array.isArray(b.options) && b.options.length > 0, `${p}: input '${b.input}' needs options`, e);
    },
  },
  confirm: {
    req: ['title', 'action_ids'], opt: ['summary', 'confirm_label', 'cancel_label'],
    check(b, p, e) {
      need(isStr(b.title, 1, 200), `${p}.title: 1-200 chars`, e);
      need(orNull(b.summary, v => isStr(v, 0, 1000)), `${p}.summary: too long`, e);
      need(isList(b.action_ids, 1, 10) && b.action_ids.every(isKey), `${p}.action_ids: 1-10 keys`, e);
      need(b.confirm_label === undefined || isStr(b.confirm_label, 0, 40), `${p}.confirm_label: too long`, e);
      need(b.cancel_label === undefined || isStr(b.cancel_label, 0, 40), `${p}.cancel_label: too long`, e);
    },
  },
  choice: {
    req: ['prompt', 'options'], opt: [],
    check(b, p, e) {
      need(isStr(b.prompt, 1, 500), `${p}.prompt: 1-500 chars`, e);
      if (isList(b.options, 2, 6)) b.options.forEach((o, i) => option(o, `${p}.options[${i}]`, e)); else e.push(`${p}.options: 2-6 options`);
    },
  },
  validation_issues: {
    req: ['form_id', 'issues'], opt: [],
    check(b, p, e) {
      need(isKey(b.form_id), `${p}.form_id: invalid`, e);
      if (!isList(b.issues, 1, 50)) return e.push(`${p}.issues: 1-50 items`);
      b.issues.forEach((it, i) => {
        const q = `${p}.issues[${i}]`;
        if (!shape(it, ['field_key', 'message'], ['step'], q, e)) return;
        need(isKey(it.field_key), `${q}.field_key: invalid`, e);
        need(isStr(it.message, 1, 300), `${q}.message: 1-300 chars`, e);
        need(orNull(it.step, v => isInt(v, 1)), `${q}.step: integer >= 1`, e);
      });
    },
  },
  progress: {
    req: ['form_id', 'completed_steps', 'total_steps'], opt: ['missing_required', 'steps'],
    check(b, p, e) {
      need(isKey(b.form_id), `${p}.form_id: invalid`, e);
      need(isInt(b.completed_steps, 0), `${p}.completed_steps: integer >= 0`, e);
      need(isInt(b.total_steps, 1), `${p}.total_steps: integer >= 1`, e);
      if (isInt(b.completed_steps, 0) && isInt(b.total_steps, 1)) need(b.completed_steps <= b.total_steps, `${p}: completed_steps cannot exceed total_steps`, e);
      need(b.missing_required === undefined || (isList(b.missing_required, 0, 100) && b.missing_required.every(isKey)), `${p}.missing_required: invalid`, e);
      if (b.steps !== undefined) {
        if (!isList(b.steps, 0, 50)) return e.push(`${p}.steps: max 50`);
        b.steps.forEach((s, i) => {
          const q = `${p}.steps[${i}]`;
          if (!shape(s, ['step', 'title', 'done'], ['missing'], q, e)) return;
          need(isInt(s.step, 1), `${q}.step: integer >= 1`, e);
          need(isStr(s.title, 1, 200), `${q}.title: 1-200 chars`, e);
          need(typeof s.done === 'boolean', `${q}.done: boolean`, e);
          need(s.missing === undefined || (isList(s.missing, 0, 50) && s.missing.every(isKey)), `${q}.missing: invalid`, e);
        });
      }
    },
  },
  guide_step: {
    req: ['form_id', 'step', 'title', 'instruction'], opt: ['field_keys'],
    check(b, p, e) {
      need(isKey(b.form_id), `${p}.form_id: invalid`, e);
      need(isInt(b.step, 1), `${p}.step: integer >= 1`, e);
      need(isStr(b.title, 1, 200), `${p}.title: 1-200 chars`, e);
      need(isStr(b.instruction, 1, 500), `${p}.instruction: 1-500 chars`, e);
      need(b.field_keys === undefined || (isList(b.field_keys, 0, 50) && b.field_keys.every(isKey)), `${p}.field_keys: invalid`, e);
    },
  },
  info_card: {
    req: ['title', 'body'], opt: ['sources'],
    check(b, p, e) {
      need(isStr(b.title, 1, 200), `${p}.title: 1-200 chars`, e);
      need(isStr(b.body, 1, 2000), `${p}.body: 1-2000 chars`, e);
      if (b.sources === undefined) return;
      if (!isList(b.sources, 0, 5)) return e.push(`${p}.sources: max 5`);
      b.sources.forEach((s, i) => {
        const q = `${p}.sources[${i}]`;
        if (!shape(s, ['title'], ['url'], q, e)) return;
        need(isStr(s.title, 1, 200), `${q}.title: 1-200 chars`, e);
        need(orNull(s.url, v => isStr(v, 0, 500) && HTTPS.test(v)), `${q}.url: must be https`, e);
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

/* ------------------------------------------------------------------ actions */
const FORCE_CONFIRM = new Set(['fill_fields', 'submit_form', 'open_url']);
const ACTIONS = {
  fill_fields: {
    req: ['form_id', 'values'],
    check(a, p, e) {
      need(isKey(a.form_id), `${p}.form_id: invalid`, e);
      if (!isObj(a.values) || Object.keys(a.values).length < 1 || Object.keys(a.values).length > 100) return e.push(`${p}.values: 1-100 entries`);
      for (const [k, v] of Object.entries(a.values)) { need(isKey(k), `${p}.values.${k}: invalid field key`, e); need(isValue(v), `${p}.values.${k}: invalid value`, e); }
    },
  },
  goto_step: { req: ['form_id', 'step'], check: (a, p, e) => { need(isKey(a.form_id), `${p}.form_id: invalid`, e); need(isInt(a.step, 1), `${p}.step: integer >= 1`, e); } },
  focus_field: { req: ['form_id', 'field_key'], check: (a, p, e) => { need(isKey(a.form_id), `${p}.form_id: invalid`, e); need(isKey(a.field_key), `${p}.field_key: invalid`, e); } },
  submit_form: { req: ['form_id'], check: (a, p, e) => need(isKey(a.form_id), `${p}.form_id: invalid`, e) },
  navigate: { req: ['screen'], check: (a, p, e) => need(isKey(a.screen), `${p}.screen: invalid`, e) },
  open_url: { req: ['url'], check: (a, p, e) => need(isStr(a.url, 1, 500) && HTTPS.test(a.url), `${p}.url: must be https`, e) },
};
export const ACTION_NAMES = Object.keys(ACTIONS);
export const requiresConfirm = a => FORCE_CONFIRM.has(a.type) || a.requires_confirm === true;

function validateBlock(b, p, e) {
  if (!isObj(b)) return e.push(`${p}: must be an object`);
  const spec = BLOCKS[b.type];
  if (!spec) return e.push(`${p}: unknown block type '${b.type}'`);
  if (shape(b, ['type', ...spec.req], spec.opt, p, e)) spec.check(b, p, e);
}
function validateAction(a, p, e) {
  if (!isObj(a)) return e.push(`${p}: must be an object`);
  const spec = ACTIONS[a.type];
  if (!spec) return e.push(`${p}: unknown action type '${a.type}'`);
  if (!shape(a, ['id', 'type', ...spec.req], ['requires_confirm'], p, e)) return;
  need(isKey(a.id), `${p}.id: invalid`, e);
  if (a.requires_confirm !== undefined) {
    need(typeof a.requires_confirm === 'boolean', `${p}.requires_confirm: boolean`, e);
    if (FORCE_CONFIRM.has(a.type)) need(a.requires_confirm === true, `${p}: '${a.type}' always requires confirmation`, e);
  }
  spec.check(a, p, e);
}

export function validateEnvelope(env) {
  const e = [];
  if (!shape(env, ['v', 'turn_id', 'blocks'], ['actions', 'meta'], 'envelope', e)) return { ok: false, errors: e };
  need(env.v === 1, 'envelope.v: must be 1', e);
  need(isStr(env.turn_id, 1, 64), 'envelope.turn_id: 1-64 chars', e);
  if (env.meta !== undefined && shape(env.meta, [], ['confidence', 'language'], 'meta', e)) {
    need(orNull(env.meta.confidence, v => isNum(v, 0, 1)), 'meta.confidence: must be 0..1', e);
    need(orNull(env.meta.language, v => isStr(v, 0, 10)), 'meta.language: too long', e);
  }
  const blocks = isList(env.blocks, 1, 20) ? env.blocks : (e.push('envelope.blocks: 1-20 blocks'), []);
  const actions = env.actions === undefined ? [] : isList(env.actions, 0, 10) ? env.actions : (e.push('envelope.actions: max 10'), []);
  blocks.forEach((b, i) => validateBlock(b, `blocks[${i}]`, e));
  actions.forEach((a, i) => validateAction(a, `actions[${i}]`, e));

  const known = actions.filter(isObj);
  const ids = known.map(a => a.id);
  need(ids.length === new Set(ids).size, 'actions: ids must be unique', e);
  const referenced = new Set(blocks.filter(b => isObj(b) && b.type === 'confirm' && Array.isArray(b.action_ids)).flatMap(b => b.action_ids));
  const unknown = [...referenced].filter(i => !ids.includes(i));
  need(unknown.length === 0, `confirm references unknown actions: ${unknown.join(', ')}`, e);
  const unasked = known.filter(a => ACTIONS[a.type] && requiresConfirm(a) && !referenced.has(a.id)).map(a => a.id);
  need(unasked.length === 0, `actions that need confirmation have no confirm block: ${unasked.join(', ')}`, e);
  return { ok: e.length === 0, errors: e };
}

/* ------------------------------------------------------------------ host form checks */
export const empty = v => v === undefined || v === null || v === '' || (Array.isArray(v) && v.length === 0);
export const optionValues = f => (f.options || []).map(o => (typeof o === 'string' ? o : o.value));

export function missingRequired(form, values, step) {
  return form.fields.filter(f => f.required && (step === undefined || f.step === step) && empty(values[f.key])).map(f => f.key);
}

/** Reject responses that mention fields or values the host's real form does not have. */
export function validateAgainstForms(env, forms) {
  const e = [], byId = Object.fromEntries(forms.map(f => [f.id, f]));
  const form = (id, p) => { if (!byId[id]) e.push(`${p}: unknown form '${id}'`); return byId[id]; };
  const field = (id, key, p) => {
    const f = form(id, p); if (!f) return null;
    const fd = f.fields.find(x => x.key === key);
    if (!fd) e.push(`${p}: unknown field '${key}' in form '${id}'`);
    return fd || null;
  };
  const value = (fd, v, p) => {
    const opts = optionValues(fd);
    if (!opts.length) return;
    if (fd.type === 'multi') { if (!Array.isArray(v) || v.some(x => !opts.includes(x))) e.push(`${p}: value not among the options of '${fd.key}'`); }
    else if (fd.type === 'select' || fd.type === 'radio') { if (typeof v !== 'string' || (v !== '' && !opts.includes(v))) e.push(`${p}: '${v}' is not an option of '${fd.key}'`); }
  };
  (env.blocks || []).forEach((b, i) => {
    if (b.type === 'field_proposal') b.items.forEach((it, j) => { const fd = field(b.form_id, it.field_key, `blocks[${i}].items[${j}]`); if (fd) value(fd, it.value, `blocks[${i}].items[${j}]`); });
    if (b.type === 'question') field(b.form_id, b.field_key, `blocks[${i}]`);
  });
  (env.actions || []).forEach((a, i) => {
    const p = `actions[${i}]`;
    if (a.type === 'fill_fields') Object.entries(a.values).forEach(([k, v]) => { const fd = field(a.form_id, k, `${p}.values.${k}`); if (fd) value(fd, v, `${p}.values.${k}`); });
    if (a.type === 'focus_field') field(a.form_id, a.field_key, p);
    if (a.type === 'goto_step' || a.type === 'submit_form') form(a.form_id, p);
  });
  return e;
}

/* ------------------------------------------------------------------ local envelopes */
let counter = 0;
const localId = () => `local_${Date.now().toString(36)}_${++counter}`;
export const textEnvelope = text => ({ v: 1, turn_id: localId(), blocks: [{ type: 'text', text }], actions: [], meta: {} });
export const errorEnvelope = (code, message, retryable = false) => ({ v: 1, turn_id: localId(), blocks: [{ type: 'error', code, message, retryable }], actions: [], meta: {} });
export const greetingEnvelope = () => ({
  v: 1, turn_id: localId(), actions: [], meta: { language: 'vi' },
  blocks: [
    { type: 'text', text: 'Chào đồng chí, tôi là GovBot. Tôi giúp đồng chí điền hồ sơ và hướng dẫn đến bước nộp. Đồng chí cứ nhắn thông tin, ví dụ: "Tôi tên là Nguyễn Văn A, sinh ngày 12/03/1985".' },
    { type: 'choice', prompt: 'Hoặc chọn một việc:', options: [{ value: 'fill', label: 'Điền hồ sơ' }, { value: 'progress', label: 'Xem tiến độ' }, { value: 'submit', label: 'Nộp hồ sơ' }] },
  ],
});

/* ------------------------------------------------------------------ actions through the host adapter */
export class ActionExecutor {
  constructor(adapter, openUrl) {
    this.adapter = adapter;
    this.openUrl = openUrl || (u => globalThis.open && globalThis.open(u, '_blank', 'noopener,noreferrer'));
  }
  async run(a) {
    const base = { id: a.id, type: a.type }, ad = this.adapter;
    try {
      switch (a.type) {
        case 'fill_fields': {
          const r = await ad.setValues(a.form_id, a.values);
          const errors = Object.entries((r && r.errors) || {}).map(([k, m]) => ({ field_key: k, message: String(m) }));
          return { ...base, ok: errors.length === 0, errors, keys: Object.keys(a.values) };
        }
        case 'goto_step': await ad.goto(a.form_id, a.step); return { ...base, ok: true };
        case 'focus_field': if (ad.focus) await ad.focus(a.form_id, a.field_key); return { ...base, ok: true };
        case 'submit_form': { const r = await ad.submit(a.form_id); return { ...base, ok: !!(r && r.ok), errors: (r && r.errors) || [] }; }
        case 'navigate':
          if (!ad.navigate) return { ...base, ok: false, error: 'Ứng dụng chưa hỗ trợ chuyển màn hình' };
          await ad.navigate(a.screen); return { ...base, ok: true };
        case 'open_url': this.openUrl(a.url); return { ...base, ok: true };
        default: return { ...base, ok: false, error: 'Hành động không được hỗ trợ' };
      }
    } catch (err) {
      return { ...base, ok: false, error: (err && err.message) || String(err) };
    }
  }
  async runMany(actions) { const out = []; for (const a of actions) out.push(await this.run(a)); return out; }
}

/* ------------------------------------------------------------------ the conversation */
export class ChatSession {
  constructor({ adapter, transport, openUrl, onChange }) {
    this.adapter = adapter; this.transport = transport; this.onChange = onChange || (() => {});
    this.exec = new ActionExecutor(adapter, openUrl);
    this.messages = []; this.busy = false; this._id = 0; this._last = null;
  }
  forms() { return this.adapter.describeForms().forms; }
  context() {
    const ctx = this.adapter.getContext ? this.adapter.getContext() : {};
    const forms = this.forms(), form = forms.find(f => f.id === ctx.form_id) || forms[0];
    const values = form ? this.adapter.getValues(form.id) : {};
    return { ...ctx, form_id: form && form.id, current_values: values, missing_required: form ? missingRequired(form, values) : [] };
  }
  _push(m) { const msg = { id: ++this._id, settled: {}, locked: false, notes: [], ...m }; this.messages.push(msg); this.onChange(); return msg; }
  _find(id) { return this.messages.find(m => m.id === id); }

  /** Validate a response, then show it. Anything invalid becomes an error block and none of its actions run. */
  async receive(raw) {
    const check = validateEnvelope(raw);
    const errors = check.ok ? validateAgainstForms(raw, this.forms()) : check.errors;
    if (errors.length) {
      console.warn('[GovBot] response rejected:', errors);
      return this._push({ role: 'bot', env: errorEnvelope('invalid_output', 'GovBot trả lời chưa đúng định dạng nên tôi không thực hiện. Đồng chí thử diễn đạt lại nhé.', true) });
    }
    const msg = this._push({ role: 'bot', env: raw });
    for (const a of raw.actions || []) {
      if (requiresConfirm(a)) continue;                         // wait for the user
      const r = await this.exec.run(a);
      if (!r.ok) { msg.notes.push(r.error || `Chưa thực hiện được thao tác ${a.type}`); this.onChange(); }
    }
    return msg;
  }
  async _ask(input) {
    this._last = input; this.busy = true; this.onChange();
    try { const raw = await this.transport.send({ ...input, context: this.context() }); this.busy = false; await this.receive(raw); }
    catch (err) {
      console.warn('[GovBot] transport failed:', err);
      this.busy = false;
      this._push({ role: 'bot', env: errorEnvelope('llm_unavailable', 'GovBot tạm thời chưa trả lời được. Đồng chí thử lại sau ít phút.', true) });
    }
    this.busy = false; this.onChange();
  }

  async send(text) {
    const t = (text || '').trim();
    if (!t || this.busy) return;
    this._push({ role: 'user', text: t });
    return this._ask({ text: t });
  }
  /** A quick-reply chip (choice option, question option or suggestion). */
  async choose(mid, { label, value, field_key, form_id }) {
    const m = this._find(mid); if (this.busy || (m && m.locked)) return;
    if (m) m.locked = true;
    this._push({ role: 'user', text: label });
    return this._ask(field_key ? { text: label, event: { type: 'answer', form_id, field_key, value } } : { text: label, event: { type: 'choice', value } });
  }
  _confirmable(m, ids) {
    const key = ids.join(',');
    return !!m && m.role === 'bot' && !m.settled[key] && m.env.blocks.some(b => b.type === 'confirm' && b.action_ids.join(',') === key);
  }
  /** The ONLY path that runs data-changing actions: the user pressed the confirm button of a confirm block. */
  async confirm(mid, ids) {
    const m = this._find(mid), key = ids.join(',');
    if (this.busy || !this._confirmable(m, ids)) return;
    m.settled[key] = 'running'; this.onChange();
    const results = await this.exec.runMany((m.env.actions || []).filter(a => ids.includes(a.id)));
    m.settled[key] = results.every(r => r.ok) ? 'ok' : 'failed'; this.onChange();
    return this._ask({ event: { type: 'action_result', ids, results } });
  }
  async cancel(mid, ids) {
    const m = this._find(mid), key = ids.join(',');
    if (this.busy || !this._confirmable(m, ids)) return;
    m.settled[key] = 'cancelled'; this.onChange();
    return this._ask({ event: { type: 'confirm', decision: 'cancel', ids } });
  }
  retry() { return this._last && !this.busy ? this._ask(this._last) : undefined; }
}
