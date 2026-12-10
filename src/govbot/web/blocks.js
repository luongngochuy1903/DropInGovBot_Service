/* GovBot block renderer. Turns validated envelope blocks into HTML.
 * Rules: every string is escaped (the LLM can never inject markup); unknown block types render nothing.
 * The widget only shows things, so no block here has a button that changes the host app. */
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const R = {
  text: b => `<div class="gb-text">${esc(b.text)}</div>`,

  table: b => `<div class="gb-card">${b.title ? `<div class="gb-h">${esc(b.title)}</div>` : ''}<div class="gb-tablewrap"><table class="gb-table">
    <thead><tr>${b.columns.map(c => `<th scope="col">${esc(c)}</th>`).join('')}</tr></thead>
    <tbody>${(b.rows || []).map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>${(b.rows || []).length ? '' : '<div class="gb-sub">Không có dữ liệu.</div>'}</div>`,

  status: b => `<div class="gb-status"><span class="gb-dots"><i></i><i></i><i></i></span>${esc(b.text || b.state)}</div>`,

  error: b => `<div class="gb-card err"><div class="gb-h">⚠ ${esc(b.message)}</div>${b.retryable ? '<div class="gb-btns"><button class="gb-btn ghost" data-gb="retry">Thử lại</button></div>' : ''}</div>`,
};

export const renderBlock = b => (R[b.type] ? R[b.type](b) : '');
export const renderBlocks = blocks => blocks.map(renderBlock).join('');
export const BLOCK_TYPES = Object.keys(R);
