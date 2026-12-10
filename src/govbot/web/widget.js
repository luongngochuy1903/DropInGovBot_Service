/* GovBot widget: <govbot-widget> (Shadow DOM, so the host app's CSS cannot break it).
 *
 * The widget is only a chat UI. It sends what the user gives and shows what comes back. It has no idea what the host app is,
 * and it never reads or changes it.
 *
 *   import { init } from '/govbot/widget.js';
 *   init({ gateway: { url: 'https://gateway.example', getToken }, container: document.getElementById('phone') });
 *   init({});                                  // no gateway: a local demo that only echoes what you type
 *
 * Options:  gateway { url, getToken }  |  transport (your own)  |  container  |  title  |  isActive() -> boolean  (hide the widget, e.g. logged out)
 * The host app can react to the widget: the element fires a bubbling `govbot:changed` event after every valid answer, so the
 * host can reload its own data if it wants to (the widget itself never touches it).
 *   bot.refresh();   // call when the host's screen changes (re-evaluates isActive)
 */
import { ChatSession, greetingEnvelope } from './core.js';
import { renderBlocks, esc } from './blocks.js';
import { BLOCK_CSS, WIDGET_CSS } from './styles.js';
import { createDemoTransport } from './demo-transport.js';
import { createHttpTransport } from './http-transport.js';

const dots = '<div class="m b"><div class="gb-status"><span class="gb-dots"><i></i><i></i><i></i></span>GovBot đang soạn…</div></div>';

class GovBotWidget extends HTMLElement {
  connectedCallback() {
    if (this._ready) return;
    this._ready = true;
    const o = this.options, root = this.attachShadow({ mode: 'open' });
    this.session = new ChatSession({
      transport: o.transport, onChange: () => this.draw(),
      onReply: env => this.dispatchEvent(new CustomEvent('govbot:changed', { bubbles: true, composed: true, detail: { turn_id: env.turn_id } })),
    });
    root.innerHTML = `<style>${BLOCK_CSS}${WIDGET_CSS}</style>
      <button class="fab" data-gb="open" aria-label="Mở GovBot" title="GovBot">🤖</button>
      <section class="panel" role="dialog" aria-label="GovBot" aria-modal="false">
        <header class="head"><span class="ava" aria-hidden="true">🤖</span><div class="t"><b>${esc(o.title)}</b><small>Trợ lý ảo</small></div>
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
    switch (el.dataset.gb) {
      case 'open': return this.open();
      case 'close': return this.close();
      case 'retry': return this.session.retry();
    }
  }

  open() {
    this.$('.panel').classList.add('open'); this.$('.fab').hidden = true;
    if (!this.session.messages.length) this.session.receive(greetingEnvelope(), { fromServer: false });
    this.draw();
    setTimeout(() => this.$('input').focus(), 280);
  }
  close() { this.$('.panel').classList.remove('open'); this.$('.fab').hidden = false; this.$('.fab').focus(); }

  /** Show or hide the whole widget depending on the host (for example: hidden on the login screen). */
  refresh() {
    const isActive = this.options.isActive, active = isActive ? !!isActive() : true;
    this.style.display = active ? '' : 'none';
    if (!active && this._ready) this.$('.panel').classList.remove('open'), (this.$('.fab').hidden = false);
  }

  draw() {
    if (!this._ready) return;
    const box = this.$('.msgs'), s = this.session;
    box.innerHTML = s.messages.map(m => m.role === 'user'
      ? `<div class="m u"><span>${esc(m.text)}</span></div>`
      : `<div class="m b">${renderBlocks(m.env.blocks)}</div>`).join('') + (s.busy ? dots : '');
    this.$('.send').disabled = s.busy;
    box.scrollTop = box.scrollHeight;
  }
}
if (!customElements.get('govbot-widget')) customElements.define('govbot-widget', GovBotWidget);

/** gateway: { url, getToken } talks to a real GovBot gateway (the host's getToken() returns a short-lived token from the host backend).
 *  Without `gateway` (or `transport`) the widget runs a local demo, so a host can see it before a gateway exists. */
export function init({ transport, gateway, container, title = 'GovBot', isActive } = {}) {
  const el = document.createElement('govbot-widget');
  const chosen = transport || (gateway ? createHttpTransport(gateway) : createDemoTransport());
  el.options = { transport: chosen, title, isActive };
  if (container) el.style.setProperty('--gb-position', 'absolute');
  (container || document.body).appendChild(el);
  return { element: el, session: el.session, open: () => el.open(), close: () => el.close(), refresh: () => el.refresh(), destroy: () => el.remove() };
}
if (typeof window !== 'undefined') window.GovBot = { init };
