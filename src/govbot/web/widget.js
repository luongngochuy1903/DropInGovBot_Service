/* GovBot widget: <govbot-widget> (Shadow DOM, so the host app's CSS cannot break it).
 *
 *   import { init } from '/govbot/widget.js';
 *   const bot = init({ adapter, container: document.getElementById('phone') });   // no gateway given: runs on the built-in mock
 *   init({ adapter, gateway: { url: 'https://gateway.example', getToken } });      // real gateway
 *   bot.refresh();   // call when the host's screen changes (shows/hides the button via adapter.isActive)
 */
import { ChatSession, greetingEnvelope } from './core.js';
import { renderBlocks, esc } from './blocks.js';
import { BLOCK_CSS, WIDGET_CSS } from './styles.js';
import { createMockTransport } from './mock-transport.js';
import { createHttpTransport } from './http-transport.js';

const dots = '<div class="m b"><div class="gb-status"><span class="gb-dots"><i></i><i></i><i></i></span>GovBot đang soạn…</div></div>';

class GovBotWidget extends HTMLElement {
  connectedCallback() {
    if (this._ready) return;
    this._ready = true;
    const o = this.options, root = this.attachShadow({ mode: 'open' });
    this.session = new ChatSession({ adapter: o.adapter, transport: o.transport, openUrl: o.openUrl, onChange: () => this.draw() });
    root.innerHTML = `<style>${BLOCK_CSS}${WIDGET_CSS}</style>
      <button class="fab" data-gb="open" aria-label="Mở GovBot" title="GovBot">🤖</button>
      <section class="panel" role="dialog" aria-label="GovBot" aria-modal="false">
        <header class="head"><span class="ava" aria-hidden="true">🤖</span><div class="t"><b>${esc(o.title)}</b><small>Trợ lý điền hồ sơ</small></div>
          <button class="x" data-gb="close" aria-label="Đóng GovBot">✕</button></header>
        <div class="msgs" role="log" aria-live="polite"></div>
        <form class="foot" autocomplete="off"><input name="q" placeholder="Nhập tin nhắn…" aria-label="Tin nhắn cho GovBot" maxlength="500"><button class="send" type="submit">Gửi</button></form>
      </section>`;
    this.$ = s => root.querySelector(s);
    root.addEventListener('click', e => this.onClick(e));
    this.$('form').addEventListener('submit', e => { e.preventDefault(); const i = this.$('input'), t = i.value; i.value = ''; this.session.send(t); });
    this.addEventListener('keydown', e => { if (e.key === 'Escape') this.close(); });
    this.refresh();
  }

  onClick(e) {
    const el = e.target.closest('[data-gb]'); if (!el || el.disabled) return;
    const mid = +(el.closest('[data-mid]') || {}).dataset?.mid, d = el.dataset, ids = d.ids ? d.ids.split(',') : [];
    switch (d.gb) {
      case 'open': return this.open();
      case 'close': return this.close();
      case 'confirm': return this.session.confirm(mid, ids);
      case 'cancel': return this.session.cancel(mid, ids);
      case 'retry': return this.session.retry();
      case 'chip':
        if (d.field) return this.session.choose(mid, { label: d.label, value: d.value, field_key: d.field, form_id: d.form });
        if (d.value !== undefined) return this.session.choose(mid, { label: d.label, value: d.value });
        return this.session.choose(mid, { label: d.label });
    }
  }

  open() {
    this.$('.panel').classList.add('open'); this.$('.fab').hidden = true;
    if (!this.session.messages.length) this.session.receive(greetingEnvelope());
    this.draw();
    setTimeout(() => this.$('input').focus(), 280);
  }
  close() { this.$('.panel').classList.remove('open'); this.$('.fab').hidden = false; this.$('.fab').focus(); }

  /** Show or hide the whole widget depending on the host (for example: hidden on the login screen). */
  refresh() {
    const ad = this.options.adapter, active = ad.isActive ? !!ad.isActive() : true;
    this.style.display = active ? '' : 'none';
    if (!active && this._ready) this.$('.panel').classList.remove('open'), (this.$('.fab').hidden = false);
  }

  draw() {
    if (!this._ready) return;
    const box = this.$('.msgs'), s = this.session;
    box.innerHTML = s.messages.map(m => m.role === 'user'
      ? `<div class="m u" data-mid="${m.id}"><span>${esc(m.text)}</span></div>`
      : `<div class="m b" data-mid="${m.id}">${renderBlocks(m.env.blocks, { settled: m.settled, locked: m.locked })}${m.notes.map(n => `<div class="gb-note">${esc(n)}</div>`).join('')}</div>`).join('') + (s.busy ? dots : '');
    this.$('.send').disabled = s.busy;
    box.scrollTop = box.scrollHeight;
  }
}
if (!customElements.get('govbot-widget')) customElements.define('govbot-widget', GovBotWidget);

/** gateway: { url, getToken } talks to a real GovBot gateway (the host's getToken() returns a short-lived token from the host backend).
 *  Without `gateway` (or `transport`) the widget runs against the built-in mock, so a host can try it before a gateway exists. */
export function init({ adapter, transport, gateway, container, title = 'GovBot', openUrl } = {}) {
  if (!adapter || typeof adapter.describeForms !== 'function') throw new Error('GovBot.init: an adapter with describeForms() is required');
  const el = document.createElement('govbot-widget');
  const chosen = transport || (gateway ? createHttpTransport({ ...gateway, adapter }) : createMockTransport(adapter));
  el.options = { adapter, transport: chosen, title, openUrl };
  if (container) el.style.setProperty('--gb-position', 'absolute');
  (container || document.body).appendChild(el);
  return { element: el, session: el.session, open: () => el.open(), close: () => el.close(), refresh: () => el.refresh(), destroy: () => el.remove() };
}
if (typeof window !== 'undefined') window.GovBot = { init };
