// Run with:  node --test tests/js
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, '..', '..', 'src', 'govbot', 'web');
const url = f => 'file://' + join(web, f).replaceAll('\\', '/');
const fx = name => JSON.parse(readFileSync(join(here, '..', '..', 'src', 'govbot', 'fixtures', name + '.json'), 'utf8'));
const { validateEnvelope, ChatSession, BLOCK_NAMES, greetingEnvelope, errorEnvelope } = await import(url('core.js'));
const { renderBlocks, BLOCK_TYPES: RENDERED } = await import(url('blocks.js'));
const { createDemoTransport } = await import(url('demo-transport.js'));

/* ---------------------------------------------------------------- parity with the Python contract */
const VALID = fx('valid'), INVALID = fx('invalid');
for (const [name, env] of Object.entries(VALID)) {
  test(`valid fixture passes: ${name}`, () => { const r = validateEnvelope(env); assert.deepEqual(r.errors, []); });
}
for (const [name, { envelope, why }] of Object.entries(INVALID)) {
  test(`invalid fixture is rejected: ${name} (${why})`, () => { assert.equal(validateEnvelope(envelope).ok, false); });
}
test('JS knows exactly the block types the fixtures cover, and the renderer draws every one of them', () => {
  const blocks = new Set(Object.values(VALID).flatMap(e => e.blocks.map(b => b.type)));
  assert.deepEqual([...blocks].sort(), [...BLOCK_NAMES].sort());
  assert.deepEqual([...RENDERED].sort(), [...BLOCK_NAMES].sort());
  assert.deepEqual([...BLOCK_NAMES].sort(), ['error', 'status', 'table', 'text']);
});
test('the built-in greeting and local errors are valid envelopes', () => {
  assert.deepEqual(validateEnvelope(greetingEnvelope()).errors, []);
  assert.deepEqual(validateEnvelope(errorEnvelope('llm_unavailable', 'x', true)).errors, []);
});
test('size limits match the Python contract', () => {
  const one = blocks => validateEnvelope({ v: 1, turn_id: 't', blocks }).ok;
  assert.equal(one([{ type: 'text', text: 'x'.repeat(2000) }]), true);
  assert.equal(one([{ type: 'text', text: 'x'.repeat(2001) }]), false);
  assert.equal(one(Array(21).fill({ type: 'text', text: 'x' })), false);
  assert.equal(one([{ type: 'table', columns: Array(12).fill('c'), rows: Array(100).fill(Array(12).fill('v')) }]), true);
  assert.equal(one([{ type: 'table', columns: Array(13).fill('c') }]), false);
  assert.equal(one([{ type: 'table', columns: ['c'], rows: Array(101).fill(['v']) }]), false);
  assert.equal(one([{ type: 'table', columns: ['c'], rows: [['x'.repeat(501)]] }]), false);
  assert.equal(validateEnvelope({ v: 1, turn_id: 't', blocks: [{ type: 'text', text: 'x' }], actions: [] }).ok, false);   // actions are gone
});

/* ---------------------------------------------------------------- the renderer never lets the LLM inject markup */
test('text and table cells are escaped', () => {
  const html = renderBlocks([
    { type: 'text', text: '<img src=x onerror=alert(1)>' },
    { type: 'table', title: '<b>t</b>', columns: ['<i>c</i>'], rows: [['<script>alert(1)</script>']] },
  ]);
  assert.ok(!/<img|<script|<b>|<i>/.test(html), html);
  assert.ok(html.includes('&lt;script&gt;'));
});
test('a table is drawn as a real table with a header and one row per record', () => {
  const html = renderBlocks([{ type: 'table', title: 'Thông tin', columns: ['Trường', 'Giá trị'], rows: [['Họ và tên', 'Lương Ngọc Huy'], ['Năm sinh', '2005']] }]);
  assert.equal((html.match(/<th /g) || []).length, 2);
  assert.equal((html.match(/<td>/g) || []).length, 4);
  assert.ok(html.includes('Lương Ngọc Huy'));
});
test('a table with no rows says so; unknown block types draw nothing', () => {
  assert.ok(renderBlocks([{ type: 'table', columns: ['a'] }]).includes('Không có dữ liệu'));
  assert.equal(renderBlocks([{ type: 'confirm', title: 'x', action_ids: ['a'] }]), '');
});
test('the only button in any block is the retry button of an error', () => {
  const html = renderBlocks(Object.values(VALID).flatMap(e => e.blocks));
  const buttons = [...html.matchAll(/data-gb="([a-z]+)"/g)].map(m => m[1]);
  assert.deepEqual([...new Set(buttons)], ['retry']);
});

/* ---------------------------------------------------------------- the conversation */
const reply = text => ({ v: 1, turn_id: 't', blocks: [{ type: 'text', text }], meta: {} });
function make(send) {
  const sent = [], replies = [];
  const transport = { send: async input => { sent.push(input); return send(input, sent.length); } };
  const session = new ChatSession({ transport, onReply: e => replies.push(e) });
  return { session, sent, replies };
}

test('send() shows the user message and sends it as ONE tagged text part, nothing else', async () => {
  const { session, sent } = make(() => reply('ok'));
  await session.send('  toi ten la Luong ngoc huy, toi sinh nam 2005  ');
  assert.deepEqual(sent, [{ inputs: [{ type: 'text', text: 'toi ten la Luong ngoc huy, toi sinh nam 2005' }] }]);
  assert.deepEqual(session.messages.map(m => m.role), ['user', 'bot']);
  assert.equal(session.messages[0].text, 'toi ten la Luong ngoc huy, toi sinh nam 2005');
});

test('empty messages and sends while busy are ignored', async () => {
  let release; const gate = new Promise(r => { release = r; });
  const { session, sent } = make(() => gate.then(() => reply('ok')));
  await session.send('   ');
  const first = session.send('a');
  await session.send('b');                                  // busy: dropped
  release(); await first;
  assert.equal(sent.length, 1);
});

test('a valid reply is shown and announced to the host (onReply), an invalid one is replaced by an error and NOT announced', async () => {
  const good = make(() => reply('xong'));
  await good.session.send('a');
  assert.equal(good.replies.length, 1);
  const bad = make(() => ({ v: 1, turn_id: 't', blocks: [{ type: 'html', html: '<b>x</b>' }], meta: {} }));
  await bad.session.send('a');
  assert.equal(bad.replies.length, 0);
  const shown = bad.session.messages.at(-1).env.blocks[0];
  assert.equal(shown.type, 'error'); assert.equal(shown.code, 'invalid_output'); assert.equal(shown.retryable, true);
});

test('an error reply from the gateway and the local greeting are not announced as a change', async () => {
  const { session, replies } = make(() => errorEnvelope('rate_limited', 'chậm thôi', true));
  await session.send('a');
  session.receive(greetingEnvelope(), { fromServer: false });
  assert.equal(replies.length, 0);
});

test('a transport failure becomes a retryable error, and retry() asks again with the same inputs', async () => {
  let n = 0;
  const { session, sent, replies } = make(() => { if (n++ === 0) throw new Error('network'); return reply('lần hai'); });
  await session.send('a');
  assert.equal(session.messages.at(-1).env.blocks[0].code, 'llm_unavailable');
  await session.retry();
  assert.equal(session.messages.at(-1).env.blocks[0].text, 'lần hai');
  assert.deepEqual(sent[0], sent[1]);
  assert.equal(replies.length, 1);
});

test('the session has no way to run anything on the host', () => {
  const { session } = make(() => reply('x'));
  for (const name of ['confirm', 'cancel', 'choose', 'exec', 'adapter']) assert.equal(session[name], undefined, name);
});

test('the demo transport only echoes the tagged inputs back as text and a table', async () => {
  const t = createDemoTransport({ delay: 0 });
  const env = await t.send({ inputs: [{ type: 'text', text: 'xin chào' }] });
  assert.deepEqual(validateEnvelope(env).errors, []);
  assert.deepEqual(env.blocks.map(b => b.type), ['text', 'table']);
  assert.deepEqual(env.blocks[1].rows, [['text', 'xin chào']]);
});
