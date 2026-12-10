// node --test tests/js/http-transport.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { createHttpTransport, GatewayError } from '../../src/govbot/web/http-transport.js';

const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });
const ENV = { v: 1, turn_id: 't_1', blocks: [{ type: 'text', text: 'ok' }], meta: {} };
const say = text => ({ inputs: [{ type: 'text', text }] });

/** A scripted gateway: handler(path, body, headers, callNo) -> {status, body}. */
function setup(handler, tokens = ['tok1', 'tok2', 'tok3']) {
  const calls = []; let t = 0, tokenCalls = 0;
  const fetchImpl = async (url, opts) => {
    const path = url.replace('https://gw.test', ''), body = JSON.parse(opts.body), headers = opts.headers;
    calls.push({ path, body, headers });
    const r = await handler(path, body, headers, calls.length);
    return reply(r.status, r.body);
  };
  const transport = createHttpTransport({ url: 'https://gw.test/', fetchImpl, getToken: async () => { tokenCalls++; return tokens[t++]; } });
  return { transport, calls, tokenCalls: () => tokenCalls };
}
const ok = (path) => (path === '/v1/session' ? { status: 200, body: { govbotSessionId: 'gs_1' } } : { status: 200, body: ENV });

test('first turn: fetches a token, starts a session (no form is sent), then chats with tagged inputs and Bearer auth', async () => {
  const { transport, calls, tokenCalls } = setup(ok);
  const env = await transport.send(say('toi ten la Luong ngoc huy, toi sinh nam 2005'));
  assert.deepEqual(env, ENV);
  assert.deepEqual(calls.map(c => c.path), ['/v1/session', '/v1/chat']);
  assert.equal(calls[0].headers.Authorization, 'Bearer tok1');
  assert.deepEqual(calls[0].body, { locale: 'vi-VN' });                                   // the widget describes nothing about the host
  assert.deepEqual(calls[1].body, { govbotSessionId: 'gs_1', inputs: [{ type: 'text', text: 'toi ten la Luong ngoc huy, toi sinh nam 2005' }] });
  assert.equal(tokenCalls(), 1);
});

test('later turns reuse the token and the session', async () => {
  const { transport, calls, tokenCalls } = setup(ok);
  await transport.send(say('a')); await transport.send(say('b'));
  assert.deepEqual(calls.map(c => c.path), ['/v1/session', '/v1/chat', '/v1/chat']);
  assert.equal(tokenCalls(), 1);
});

test('an expired token is replaced once and the turn is retried', async () => {
  let n = 0;
  const { transport, calls, tokenCalls } = setup((path) => {
    if (path === '/v1/chat' && n++ === 0) return { status: 401, body: { error: { code: 'token_expired', message: 'x' } } };
    return ok(path);
  });
  const env = await transport.send(say('a'));
  assert.deepEqual(env, ENV);
  assert.equal(tokenCalls(), 2);
  assert.equal(calls.at(-1).headers.Authorization, 'Bearer tok2');
  assert.deepEqual(calls.map(c => c.path), ['/v1/session', '/v1/chat', '/v1/session', '/v1/chat']);
});

test('an unknown session starts a new one (same token) and retries once', async () => {
  let n = 0;
  const { transport, calls, tokenCalls } = setup((path) => {
    if (path === '/v1/chat' && n++ === 0) return { status: 404, body: { error: { code: 'session_not_found' } } };
    return ok(path);
  });
  assert.deepEqual(await transport.send(say('a')), ENV);
  assert.equal(tokenCalls(), 1);
  assert.equal(calls.filter(c => c.path === '/v1/session').length, 2);
});

test('it gives up after one retry instead of looping', async () => {
  const { transport, calls } = setup((path) => (path === '/v1/session' ? ok(path) : { status: 401, body: { error: { code: 'token_expired' } } }));
  const env = await transport.send(say('a'));
  assert.equal(env.blocks[0].type, 'error'); assert.equal(env.blocks[0].code, 'unauthorized'); assert.equal(env.blocks[0].retryable, false);
  assert.ok(calls.length <= 4);
});

test('rate limiting becomes a retryable error block that says how long to wait', async () => {
  const { transport } = setup((path) => (path === '/v1/session' ? ok(path) : { status: 429, body: { error: { code: 'rate_limited', retryAfter: 17 } } }));
  const env = await transport.send(say('a'));
  assert.equal(env.blocks[0].code, 'rate_limited'); assert.equal(env.blocks[0].retryable, true); assert.match(env.blocks[0].message, /17/);
});

test('an exhausted daily quota is not retryable', async () => {
  const { transport } = setup((path) => (path === '/v1/session' ? ok(path) : { status: 429, body: { error: { code: 'quota_exceeded' } } }));
  assert.equal((await transport.send(say('a'))).blocks[0].retryable, false);
});

test('forbidden origin or disabled tenant is shown as unauthorized, not as an exception', async () => {
  const { transport } = setup(() => ({ status: 403, body: { error: { code: 'origin_not_allowed' } } }));
  assert.equal((await transport.send(say('a'))).blocks[0].code, 'unauthorized');
});

test('server and network failures are thrown so the chat shows its generic "try again" message', async () => {
  const s1 = setup(() => ({ status: 502, body: { error: { code: 'llm_unavailable' } } }));
  await assert.rejects(s1.transport.send(say('a')), e => e instanceof GatewayError && e.status === 502);
  const t = createHttpTransport({ url: 'https://gw.test', getToken: async () => 't', fetchImpl: async () => { throw new TypeError('failed'); } });
  await assert.rejects(t.send(say('a')), e => e instanceof GatewayError && e.code === 'network');
});

test('over-long text is trimmed to what the gateway accepts; unknown input tags pass through untouched', async () => {
  const { transport, calls } = setup(ok);
  await transport.send({ inputs: [{ type: 'text', text: 'x'.repeat(5000) }, { type: 'voice', ref: 'r1' }] });
  const sent = calls.at(-1).body.inputs;
  assert.equal(sent[0].text.length, 4000);
  assert.deepEqual(sent[1], { type: 'voice', ref: 'r1' });
});

test('nothing but the tagged inputs and the session id is sent to /v1/chat (no context, no events)', async () => {
  const { transport, calls } = setup(ok);
  await transport.send({ inputs: [{ type: 'text', text: 'a' }], context: { form_id: 'x' }, event: { type: 'answer' }, text: 'old' });
  assert.deepEqual(Object.keys(calls.at(-1).body).sort(), ['govbotSessionId', 'inputs']);
});

test('reset() forgets the token and the session (for example after the user logs out)', async () => {
  const { transport, tokenCalls } = setup(ok);
  await transport.send(say('a')); transport.reset(); await transport.send(say('b'));
  assert.equal(tokenCalls(), 2);
});

test('url and getToken are required', () => {
  assert.throws(() => createHttpTransport({}), /required/);
});
