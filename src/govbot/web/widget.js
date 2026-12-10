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
 * Files and images: shown (a paperclip) only when the tenant allows them. They are uploaded to the gateway first; the widget never
 * reads their content.
 */
import { ChatSession, errorEnvelope, greetingEnvelope } from './core.js';
import { renderBlocks, esc } from './blocks.js';
import { BLOCK_CSS, WIDGET_CSS } from './styles.js';
import { createDemoTransport } from './demo-transport.js';
import { createHttpTransport } from './http-transport.js';

const MAX_FILES = 4;                                   // plus the text part = the gateway's 5 parts per turn
const KINDS = { image: ['image/png', 'image/jpeg'], file: ['application/pdf'] };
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
        <form class="foot" autocomplete="off">
          <div class="chips" hidden></div>
          <button class="attach" type="button" data-gb="attach" aria-label="Đính kèm ảnh hoặc tệp" title="Đính kèm ảnh hoặc tệp" hidden>📎</button>
          <input type="file" name="f" multiple hidden>
          <input name="q" placeholder="Nhập tin nhắn…" aria-label="Tin nhắn cho GovBot" maxlength="500"><button class="send" type="submit">Gửi</button>
        </form>
      </section>`;
    this.$ = s => root.querySelector(s);
    root.addEventListener('click', e => this.onClick(e));
    this.pending = []; this.caps = { inputs: ['text'], maxUploadBytes: 0 };
    this.$('form').addEventListener('submit', e => {
      e.preventDefault();
      const i = this.$('input[name=q]'), t = i.value, files = this.pending;
      i.value = ''; this.pending = []; this.drawChips();
      this.session.send(t, files);
    });
    this.$('input[name=f]').addEventListener('change', e => { this.attach([...e.target.files]); e.target.value = ''; });
    this.addEventListener('keydown', e => { if (e.key === 'Escape') this.close(); });
    this.refresh();
  }

  onClick(e) {
    const el = e.target.closest('[data-gb]'); if (!el || el.disabled) return;
    switch (el.dataset.gb) {
      case 'open': return this.open();
      case 'close': return this.close();
      case 'retry': return this.session.retry();
      case 'attach': return this.$('input[name=f]').click();
      case 'unattach': this.pending.splice(Number(el.dataset.i), 1); return this.drawChips();
    }
  }

  open() {
    this.$('.panel').classList.add('open'); this.$('.fab').hidden = true;
    if (!this.session.messages.length) this.session.receive(greetingEnvelope(), { fromServer: false });
    this.draw();
    this.loadCaps();
    setTimeout(() => this.$('input[name=q]').focus(), 280);
  }

  /** Ask the transport what this tenant may send; the paperclip only appears when files or images are allowed. */
  async loadCaps() {
    const t = this.options.transport;
    if (this._caps || typeof t.capabilities !== 'function') return;
    this._caps = true;
    try { this.caps = await t.capabilities(); } catch { this._caps = false; return; }       // no gateway yet: try again next time it opens
    const kinds = ['image', 'file'].filter(k => this.caps.inputs.includes(k));
    this.$('.attach').hidden = !kinds.length;
    this.$('input[name=f]').accept = kinds.flatMap(k => KINDS[k]).join(',');
  }

  /** Checks only what is cheap and local (count, size, declared type); the gateway judges the real content. */
  attach(files) {
    const allowed = ['image', 'file'].filter(k => this.caps.inputs.includes(k)).flatMap(k => KINDS[k]), max = this.caps.maxUploadBytes;
    const say = m => this.session.receive(errorEnvelope('unsupported_input', m, false), { fromServer: false });
    for (const f of files) {
      if (this.pending.length >= MAX_FILES) { say(`Mỗi lần gửi tối đa ${MAX_FILES} tệp.`); break; }
      if (!allowed.includes(f.type)) { say(`"${f.name}": chỉ nhận ảnh PNG, JPEG hoặc tệp PDF.`.slice(0, 300)); continue; }
      if (max && f.size > max) { say(`"${f.name}" lớn hơn ${Math.round(max / 1048576)} MB.`.slice(0, 300)); continue; }
      this.pending.push(f);
    }
    this.drawChips();
  }

  drawChips() {
    const box = this.$('.chips');
    box.hidden = !this.pending.length;
    box.innerHTML = this.pending.map((f, i) => `<span class="chip">📎 ${esc(f.name)}<button type="button" data-gb="unattach" data-i="${i}" aria-label="Bỏ tệp ${esc(f.name)}">✕</button></span>`).join('');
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
      ? `<div class="m u">${(m.files || []).map(n => `<span class="gb-file">📎 ${esc(n)}</span>`).join('')}${m.text ? `<span>${esc(m.text)}</span>` : ''}</div>`
      : `<div class="m b">${renderBlocks(m.env.blocks)}</div>`).join('') + (s.busy ? dots : '');
    this.$('.send').disabled = s.busy; this.$('.attach').disabled = s.busy;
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
