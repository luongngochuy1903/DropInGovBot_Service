// node --test tests/js/files.test.mjs   (files and images: upload first, then the chat carries only ids)
import test from 'node:test';
import assert from 'node:assert/strict';
import { ChatSession, validateEnvelope } from '../../src/govbot/web/core.js';
import { createHttpTransport } from '../../src/govbot/web/http-transport.js';
import { createDemoTransport } from '../../src/govbot/web/demo-transport.js';

const ENV = { v: 1, turn_id: 't_1', blocks: [{ type: 'text', text: 'ok' }], meta: {} };
const png = (name = 'cccd.png') => new File([new Uint8Array(32)], name, { type: 'image/png' });

/* ---------------------------------------------------------------- ChatSession */
function session(transport) {
  const s = new ChatSession({ transport });
  return s;
}

test('files are uploaded first and the chat carries only their ids, before the text', async () => {
  const sent = [], uploaded = [];
  const s = session({
    async upload(f) { uploaded.push(f.name); return { fileId: 'up_0123456789abcdef', kind: 'image', name: f.name }; },
    async send(i) { sent.push(i); return ENV; },
  });
  await s.send('đây là CCCD', [png()]);
  assert.deepEqual(uploaded, ['cccd.png']);
  assert.deepEqual(sent, [{ inputs: [{ type: 'image', fileId: 'up_0123456789abcdef' }, { type: 'text', text: 'đây là CCCD' }] }]);
  assert.deepEqual(s.messages[0], { id: 1, role: 'user', text: 'đây là CCCD', files: ['cccd.png'] });
  assert.equal(JSON.stringify(sent).includes('base64'), false);
});

test('a file with no text is a valid turn; no file and no text is still ignored', async () => {
  const sent = [];
  const s = session({ async upload() { return { fileId: 'up_aaaaaaaaaaaaaaaa', kind: 'file', name: 'a.pdf' }; }, async send(i) { sent.push(i); return ENV; } });
  await s.send('', []);
  await s.send('   ', []);
  assert.equal(sent.length, 0);
  await s.send('', [new File([new Uint8Array(32)], 'a.pdf', { type: 'application/pdf' })]);
  assert.deepEqual(sent[0].inputs, [{ type: 'file', fileId: 'up_aaaaaaaaaaaaaaaa' }]);
});

test('a failed upload shows the reason, sends no chat request and leaves the session usable', async () => {
  let chats = 0, fail = true;
  const s = session({
    async upload() { if (fail) throw new Error('Chỉ nhận ảnh PNG, JPEG hoặc tệp PDF.'); return { fileId: 'up_bbbbbbbbbbbbbbbb', kind: 'image', name: 'x' }; },
    async send() { chats++; return ENV; },
  });
  await s.send('xem giúp', [png()]);
  assert.equal(chats, 0);
  assert.equal(s.busy, false);
  const last = s.messages.at(-1);
  assert.equal(last.role, 'bot');
  assert.deepEqual(last.env.blocks[0], { type: 'error', code: 'unsupported_input', message: 'Chỉ nhận ảnh PNG, JPEG hoặc tệp PDF.', retryable: false });
  assert.equal(validateEnvelope(last.env).ok, true);
  fail = false;
  await s.send('thử lại', [png()]);
  assert.equal(chats, 1);
});

test('a transport that cannot upload says so instead of dropping the file', async () => {
  const s = session({ async send() { return ENV; } });
  await s.send('x', [png()]);
  assert.match(s.messages.at(-1).env.blocks[0].message, /chưa bật/);
});

test('retry() after a failed chat does not upload the files again', async () => {
  let uploads = 0, fails = 1;
  const s = session({
    async upload() { uploads++; return { fileId: 'up_cccccccccccccccc', kind: 'image', name: 'x' }; },
    async send() { if (fails-- > 0) throw new Error('down'); return ENV; },
  });
  await s.send('a', [png()]);
  await s.retry();
  assert.equal(uploads, 1);
});

/* ---------------------------------------------------------------- HTTP transport */
function gateway(handler) {
  const calls = [];
  const fetchImpl = async (url, opts) => {
    const path = url.replace('https://gw.test', '');
    calls.push({ path, opts });
    const r = handler(path, opts);
    return { ok: r.status < 400, status: r.status, json: async () => r.body };
  };
  return { calls, transport: createHttpTransport({ url: 'https://gw.test', fetchImpl, getToken: async () => 'tok' }) };
}
const session200 = inputs => ({ status: 200, body: { govbotSessionId: 'gs_1', config: { blocks: ['text'], inputs, maxUploadBytes: 5242880 } } });

test('capabilities() starts the session and reports what the tenant allows', async () => {
  const { transport, calls } = gateway(p => (p === '/v1/session' ? session200(['text', 'image']) : { status: 500, body: {} }));
  assert.deepEqual(await transport.capabilities(), { inputs: ['text', 'image'], maxUploadBytes: 5242880 });
  assert.deepEqual(calls.map(c => c.path), ['/v1/session']);
});

test('an old gateway without config only allows text', async () => {
  const { transport } = gateway(() => ({ status: 200, body: { govbotSessionId: 'gs_1' } }));
  assert.deepEqual(await transport.capabilities(), { inputs: ['text'], maxUploadBytes: 0 });
});

test('upload sends the RAW file with the session, a safe filename and the token', async () => {
  const { transport, calls } = gateway(p => (p === '/v1/session' ? session200(['text', 'image']) : { status: 200, body: { fileId: 'up_0123456789abcdef', kind: 'image', name: 'cccd huy.png' } }));
  const f = png('cccd huy.png');
  const r = await transport.upload(f);
  assert.equal(r.fileId, 'up_0123456789abcdef');
  const up = calls.find(c => c.path === '/v1/upload');
  assert.equal(up.opts.body, f);                                                         // the File itself, not JSON or base64
  assert.deepEqual(up.opts.headers, { 'Content-Type': 'image/png', Authorization: 'Bearer tok', 'X-Govbot-Session': 'gs_1', 'X-Filename': 'cccd%20huy.png' });
});

test('upload errors come back as messages written for the user', async () => {
  const cases = { unsupported_type: /PNG, JPEG/, payload_too_large: /quá lớn/, input_not_allowed: /chưa bật/, session_upload_limit: /quá nhiều/ };
  for (const [code, rx] of Object.entries(cases)) {
    const { transport } = gateway(p => (p === '/v1/session' ? session200(['text', 'image']) : { status: 415, body: { error: { code, message: 'x' } } }));
    await assert.rejects(transport.upload(png()), e => rx.test(e.message) && e.code === code);
  }
});

test('an expired session while uploading starts a fresh one and retries once', async () => {
  let sessions = 0, uploads = 0;
  const { transport } = gateway(p => {
    if (p === '/v1/session') { sessions++; return session200(['text', 'image']); }
    return ++uploads === 1 ? { status: 404, body: { error: { code: 'session_not_found', message: 'x' } } } : { status: 200, body: { fileId: 'up_dddddddddddddddd', kind: 'image', name: 'a' } };
  });
  assert.equal((await transport.upload(png())).fileId, 'up_dddddddddddddddd');
  assert.equal(sessions, 2);
});

test('opening the widget and a fast first message share ONE session and ONE token request', async () => {
  let sessions = 0, tokens = 0;
  const fetchImpl = async (url) => {
    const path = url.replace('https://gw.test', '');
    await new Promise(r => setTimeout(r, 5));
    if (path === '/v1/session') { sessions++; return { ok: true, status: 200, json: async () => ({ govbotSessionId: 'gs_1', config: { inputs: ['text'] } }) }; }
    return { ok: true, status: 200, json: async () => ENV };
  };
  const transport = createHttpTransport({ url: 'https://gw.test', fetchImpl, getToken: async () => { tokens++; await new Promise(r => setTimeout(r, 5)); return 'tok'; } });
  await Promise.all([transport.capabilities(), transport.send({ inputs: [{ type: 'text', text: 'hi' }] }), transport.send({ inputs: [{ type: 'text', text: 'again' }] })]);
  assert.equal(sessions, 1);
  assert.equal(tokens, 1);
});

/* ---------------------------------------------------------------- demo transport */
test('the demo transport accepts files by name and type only and echoes the ids', async () => {
  const t = createDemoTransport({ delay: 0 });
  assert.ok((await t.capabilities()).inputs.includes('image'));
  const up = await t.upload(png());
  assert.deepEqual([up.kind, up.name], ['image', 'cccd.png']);
  const env = await t.send({ inputs: [{ type: 'image', fileId: up.fileId }, { type: 'text', text: 'hi' }] });
  assert.equal(validateEnvelope(env).ok, true);
  assert.deepEqual(env.blocks[1].rows, [['image', up.fileId], ['text', 'hi']]);
});
