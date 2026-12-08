// node --test tests/js/http-transport.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import { createHttpTransport, GatewayError } from '../../src/govbot/web/http-transport.js';

const adapter = { describeForms: () => ({ forms: [{ id: 'profile', title: 'Hồ sơ', steps: [], fields: [] }] }) };
const reply = (status, body) => ({ ok: status < 400, status, json: async () => body });
const ENV = { v: 1, turn_id: 't_1', blocks: [{ type: 'text', text: 'ok' }], actions: [], meta: {} };

/** A scripted gateway: handler(path, body, headers, callNo) -> {status, body}. */
function setup(handler, tokens = ['tok1', 'tok2', 'tok3']) {
  const calls = []; let t = 0, tokenCalls = 0;
  const fetchImpl = async (url, opts) => {
    const path = url.replace('https://gw.test', ''), body = JSON.parse(opts.body), headers = opts.headers;
    calls.push({ path, body, headers });
    const r = await handler(path, body, headers, calls.length);
    return reply(r.status, r.body);
  };
  const transport = createHttpTransport({ url: 'https://gw.test/', adapter, fetchImpl, getToken: async () => { tokenCalls++; return tokens[t++]; } });
  return { transport, calls, tokenCalls: () => tokenCalls };
}
const ok = (path) => (path === '/v1/session' ? { status: 200, body: { govbotSessionId: 'gs_1' } } : { status: 200, body: ENV });

test('first turn: fetches a token, starts a session with the form description, then chats with Bearer auth', async () => {
  const { transport, calls, tokenCalls } = setup(ok);
  const env = await transport.send({ text: 'xin chào', context: { form_id: 'profile' } });
  assert.deepEqual(env, ENV);
  assert.deepEqual(calls.map(c => c.path), ['/v1/session', '/v1/chat']);
  assert.equal(calls[0].headers.Authorization, 'Bearer tok1');
  assert.equal(calls[0].body.formSchema.forms[0].id, 'profile');
  assert.deepEqual(calls[1].body, { govbotSessionId: 'gs_1', text: 'xin chào', context: { form_id: 'profile' } });
  assert.equal(tokenCalls(), 1);
});

test('later turns reuse the token and the session', async () => {
  const { transport, calls, tokenCalls } = setup(ok);
  await transport.send({ text: 'a' }); await transport.send({ text: 'b' });
  assert.deepEqual(calls.map(c => c.path), ['/v1/session', '/v1/chat', '/v1/chat']);
  assert.equal(tokenCalls(), 1);
});

test('an expired token is replaced once and the turn is retried', async () => {
  let n = 0;
  const { transport, calls, tokenCalls } = setup((path) => {
    if (path === '/v1/chat' && n++ === 0) return { status: 401, body: { error: { code: 'token_expired', message: 'x' } } };
    return ok(path);
  });
  const env = await transport.send({ text: 'a' });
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
  assert.deepEqual(await transport.send({ text: 'a' }), ENV);
  assert.equal(tokenCalls(), 1);
  assert.equal(calls.filter(c => c.path === '/v1/session').length, 2);
});

test('it gives up after one retry instead of looping', async () => {
  const { transport, calls } = setup((path) => (path === '/v1/session' ? ok(path) : { status: 401, body: { error: { code: 'token_expired' } } }));
  const env = await transport.send({ text: 'a' });
  assert.equal(env.blocks[0].type, 'error'); assert.equal(env.blocks[0].code, 'unauthorized'); assert.equal(env.blocks[0].retryable, false);
  assert.ok(calls.length <= 4);
});

test('rate limiting becomes a retryable error block that says how long to wait', async () => {
  const { transport } = setup((path) => (path === '/v1/session' ? ok(path) : { status: 429, body: { error: { code: 'rate_limited', retryAfter: 17 } } }));
  const env = await transport.send({ text: 'a' });
  assert.equal(env.blocks[0].code, 'rate_limited'); assert.equal(env.blocks[0].retryable, true); assert.match(env.blocks[0].message, /17/);
});

test('an exhausted daily quota is not retryable', async () => {
  const { transport } = setup((path) => (path === '/v1/session' ? ok(path) : { status: 429, body: { error: { code: 'quota_exceeded' } } }));
  const env = await transport.send({ text: 'a' });
  assert.equal(env.blocks[0].retryable, false);
});

test('forbidden origin or disabled tenant is shown as unauthorized, not as an exception', async () => {
  const { transport } = setup(() => ({ status: 403, body: { error: { code: 'origin_not_allowed' } } }));
  assert.equal((await transport.send({ text: 'a' })).blocks[0].code, 'unauthorized');
});

test('server and network failures are thrown so the chat shows its generic "try again" message', async () => {
  const s1 = setup(() => ({ status: 502, body: { error: { code: 'llm_unavailable' } } }));
  await assert.rejects(s1.transport.send({ text: 'a' }), e => e instanceof GatewayError && e.status === 502);
  const t = createHttpTransport({ url: 'https://gw.test', adapter, getToken: async () => 't', fetchImpl: async () => { throw new TypeError('failed'); } });
  await assert.rejects(t.send({ text: 'a' }), e => e instanceof GatewayError && e.code === 'network');
});

test('long host error messages are trimmed so they cannot block a turn', async () => {
  const { transport, calls } = setup(ok);
  const long = 'x'.repeat(900);
  await transport.send({ event: { type: 'action_result', ids: ['a'], results: [{ id: 'a', type: 'fill_fields', ok: false, error: long, keys: ['k'], errors: [{ field_key: 'phone', message: long }] }] }, context: {} });
  const ev = calls.at(-1).body.event;
  assert.equal(ev.results[0].error.length, 300); assert.equal(ev.results[0].errors[0].message.length, 300);
  assert.equal(ev.results[0].keys, undefined);
});

test('reset() forgets the token and the session (for example after the user logs out)', async () => {
  const { transport, tokenCalls } = setup(ok);
  await transport.send({ text: 'a' }); transport.reset(); await transport.send({ text: 'b' });
  assert.equal(tokenCalls(), 2);
});

test('url and getToken are required', () => {
  assert.throws(() => createHttpTransport({ adapter }), /required/);
});
