/* GovBot block renderer. Turns validated envelope blocks into HTML.
 * Rules: every string is escaped (the LLM can never inject markup); unknown block types render nothing.
 * Interactive elements carry data-gb attributes; the widget handles the clicks (see widget.js).
 * ctx (optional): { settled: { "<action ids>": 'running'|'ok'|'failed'|'cancelled' }, locked: boolean } */
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const val = v => Array.isArray(v) ? v.join(', ') : v;
const pct = c => Math.round(c * 100) + '%';
const DONE = { running: 'Đang thực hiện…', ok: '✓ Đã thực hiện', failed: '⚠ Chưa thực hiện được', cancelled: 'Đã hủy' };

const chip = (o, extra = '', locked = false, soft = false) =>
  `<button class="gb-chip${soft ? ' soft' : ''}" data-gb="chip" data-label="${esc(o.label)}"${o.value !== undefined ? ` data-value="${esc(o.value)}"` : ''}${extra}${locked ? ' disabled' : ''}>${esc(o.label)}</button>`;

const R = {
  text: b => `<div class="gb-text">${esc(b.text)}</div>`,

  field_proposal: b => `<div class="gb-card"><div class="gb-h">Thông tin tôi đọc được</div>${b.items.map(i =>
    `<div class="gb-row"><span>${esc(i.label || i.field_key)}</span><b>${esc(val(i.value))}</b>
       <i class="gb-conf ${i.confidence < 0.85 ? 'low' : ''}" title="nguồn: ${esc(i.source)}">${pct(i.confidence)} · ${esc(i.source)}</i></div>`).join('')}</div>`,

  question: (b, ctx) => `<div class="gb-card"><div class="gb-h">${esc(b.prompt)}</div>${
    ['select', 'radio', 'multi'].includes(b.input)
      ? `<div class="gb-opts">${(b.options || []).map(o => chip(o, ` data-field="${esc(b.field_key)}" data-form="${esc(b.form_id)}"`, ctx.locked)).join('')}</div>`
      : `<div class="gb-input"><span>${esc(b.input)}</span><em>nhập câu trả lời ở ô bên dưới…</em></div>`}${
    (b.suggestions || []).length ? `<div class="gb-opts">${b.suggestions.map(s => chip({ label: s }, '', ctx.locked, true)).join('')}</div>` : ''}</div>`,

  confirm: (b, ctx) => {
    const ids = b.action_ids.join(','), st = (ctx.settled || {})[ids];
    return `<div class="gb-card gb-confirm"><div class="gb-h">${esc(b.title)}</div>${b.summary ? `<div class="gb-sub">${esc(b.summary)}</div>` : ''}${st
      ? `<div class="gb-done ${esc(st)}">${DONE[st] || ''}</div>`
      : `<div class="gb-btns"><button class="gb-btn ghost" data-gb="cancel" data-ids="${esc(ids)}">${esc(b.cancel_label || 'Hủy')}</button><button class="gb-btn" data-gb="confirm" data-ids="${esc(ids)}">${esc(b.confirm_label || 'Xác nhận')}</button></div>`}</div>`;
  },

  choice: (b, ctx) => `<div class="gb-card"><div class="gb-h">${esc(b.prompt)}</div><div class="gb-opts">${b.options.map(o => chip(o, '', ctx.locked)).join('')}</div></div>`,

  validation_issues: b => `<div class="gb-card err"><div class="gb-h">Cần sửa ${b.issues.length} lỗi</div>${b.issues.map(i =>
    `<div class="gb-issue"><b>${esc(i.field_key)}</b>${i.step ? ` <small>(bước ${i.step})</small>` : ''}<div>${esc(i.message)}</div></div>`).join('')}</div>`,

  progress: b => `<div class="gb-card"><div class="gb-h">Tiến độ hồ sơ: ${b.completed_steps}/${b.total_steps} bước</div>
    <div class="gb-bar"><i style="width:${Math.round(b.completed_steps / b.total_steps * 100)}%"></i></div>${(b.steps || []).map(s =>
    `<div class="gb-step ${s.done ? 'done' : ''}"><span>${s.done ? '✓' : '○'}</span>${esc(s.title)}${(s.missing || []).length ? `<small> — thiếu: ${esc(s.missing.join(', '))}</small>` : ''}</div>`).join('')}</div>`,

  guide_step: b => `<div class="gb-card guide"><div class="gb-h">👉 Bước ${b.step}: ${esc(b.title)}</div><div class="gb-sub">${esc(b.instruction)}</div></div>`,

  info_card: b => `<div class="gb-card info"><div class="gb-h">${esc(b.title)}</div><div class="gb-sub">${esc(b.body)}</div>${(b.sources || []).map(s =>
    s.url ? `<a class="gb-src" href="${esc(s.url)}" target="_blank" rel="noopener noreferrer">📎 ${esc(s.title)}</a>` : `<span class="gb-src">📎 ${esc(s.title)}</span>`).join('')}</div>`,

  status: b => `<div class="gb-status"><span class="gb-dots"><i></i><i></i><i></i></span>${esc(b.text || b.state)}</div>`,

  error: b => `<div class="gb-card err"><div class="gb-h">⚠ ${esc(b.message)}</div>${b.retryable ? '<div class="gb-btns"><button class="gb-btn ghost" data-gb="retry">Thử lại</button></div>' : ''}</div>`,
};

export const renderBlock = (b, ctx = {}) => (R[b.type] ? R[b.type](b, ctx) : '');
export const renderBlocks = (blocks, ctx = {}) => blocks.map(b => renderBlock(b, ctx)).join('');
export const describeAction = a => `${a.type}${a.requires_confirm ? ' · cần xác nhận' : ''}`;
export const BLOCK_TYPES = Object.keys(R);
