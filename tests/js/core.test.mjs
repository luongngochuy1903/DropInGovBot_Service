// Run with:  node --test tests/js
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join } from 'node:path';

const here = dirname(fileURLToPath(import.meta.url));
const web = join(here, '..', '..', 'src', 'govbot', 'web');
const fx = name => JSON.parse(readFileSync(join(here, '..', '..', 'src', 'govbot', 'fixtures', name + '.json'), 'utf8'));
const { validateEnvelope, validateAgainstForms, ChatSession, ActionExecutor, missingRequired, BLOCK_NAMES, ACTION_NAMES, greetingEnvelope } =
  await import('file://' + join(web, 'core.js').replaceAll('\\', '/'));
const { createMockTransport } = await import('file://' + join(web, 'mock-transport.js').replaceAll('\\', '/'));

/* ---------------------------------------------------------------- parity with the Python contract */
const VALID = fx('valid'), INVALID = fx('invalid');
for (const [name, env] of Object.entries(VALID)) {
  test(`valid fixture passes: ${name}`, () => { const r = validateEnvelope(env); assert.deepEqual(r.errors, []); });
}
for (const [name, { envelope, why }] of Object.entries(INVALID)) {
  test(`invalid fixture is rejected: ${name} (${why})`, () => { assert.equal(validateEnvelope(envelope).ok, false); });
}
test('JS knows exactly the block and action types the fixtures cover', () => {
  const blocks = new Set(Object.values(VALID).flatMap(e => e.blocks.map(b => b.type)));
  const actions = new Set(Object.values(VALID).flatMap(e => e.actions.map(a => a.type)));
  assert.deepEqual([...blocks].sort(), [...BLOCK_NAMES].sort());
  assert.deepEqual([...actions].sort(), [...ACTION_NAMES].sort());
});
test('the built-in greeting is a valid envelope', () => assert.deepEqual(validateEnvelope(greetingEnvelope()).errors, []));

/* ---------------------------------------------------------------- a fake host app */
const FORM = {
  id: 'profile', title: 'Hồ sơ',
  steps: [{ step: 1, title: 'Thông tin cá nhân' }, { step: 2, title: 'Thông tin Đảng' }],
  fields: [
    { key: 'full_name', label: '01) Họ và tên', type: 'text', required: true, step: 1 },
    { key: 'dob', label: '02) Ngày sinh', type: 'date', required: true, step: 1 },
    { key: 'gender', label: '03) Giới tính', type: 'select', required: true, step: 1, options: ['Nam', 'Nữ'] },
    { key: 'phone', label: 'Số điện thoại', type: 'text', required: false, step: 1 },
    { key: 'card_no', label: 'Số thẻ đảng', type: 'text', required: true, step: 2 },
  ],
};
function makeHost({ editable = true } = {}) {
  const values = {}, calls = [];
  return {
    values, calls,
    adapter: {
      describeForms: () => ({ forms: [FORM] }),
      getValues: () => ({ ...values }),
      async setValues(f, v) { calls.push(['setValues', f, v]); if (!editable) throw new Error('Phiếu không ở trạng thái chỉnh sửa'); Object.assign(values, v); return { errors: v.phone === 'bad' ? { phone: 'Số điện thoại gồm 10 chữ số' } : {} }; },
      async goto(f, s) { calls.push(['goto', f, s]); },
      async focus(f, k) { calls.push(['focus', f, k]); },
      async submit(f) { calls.push(['submit', f]); return missingRequired(FORM, values).length ? { ok: false, errors: [{ field_key: 'card_no', step: 2, message: 'Bắt buộc' }] } : { ok: true }; },
      getContext: () => ({ screen: 'form.step1', form_id: 'profile', editable }),
      isActive: () => true,
    },
  };
}
const env = (blocks, actions = []) => ({ v: 1, turn_id: 't', blocks, actions, meta: {} });
const fillEnv = values => env(
  [{ type: 'text', text: 'ok' }, { type: 'confirm', title: 'Điền?', action_ids: ['a1'] }],
  [{ id: 'a1', type: 'fill_fields', form_id: 'profile', values }]);
const scripted = (...envs) => ({ sent: [], async send(input) { this.sent.push(input); return envs.shift() || env([{ type: 'text', text: 'hết kịch bản' }]); } });
const session = (host, transport) => new ChatSession({ adapter: host.adapter, transport });
const last = s => s.messages[s.messages.length - 1];

/* ---------------------------------------------------------------- validation against the host's real form */
test('rejects fields the host form does not have', () => {
  const e = validateAgainstForms(fillEnv({ salary: '1' }), [FORM]);
  assert.match(e.join(), /unknown field 'salary'/);
});
test('rejects an option value the field does not offer', () => {
  assert.match(validateAgainstForms(fillEnv({ gender: 'Khác' }), [FORM]).join(), /not an option/);
  assert.deepEqual(validateAgainstForms(fillEnv({ gender: 'Nữ', full_name: 'A' }), [FORM]), []);
});
test('rejects an unknown form id', () => {
  const e = fillEnv({ full_name: 'A' }); e.actions[0].form_id = 'other';
  assert.match(validateAgainstForms(e, [FORM]).join(), /unknown form/);
});

/* ---------------------------------------------------------------- the confirm gate */
test('fill_fields does NOT touch the form until the user confirms', async () => {
  const host = makeHost(), s = session(host, scripted(fillEnv({ full_name: 'Nguyễn Văn A' }), env([{ type: 'text', text: 'xong' }])));
  await s.send('điền giúp');
  assert.equal(host.calls.length, 0, 'nothing may run before confirmation');
  const m = last(s);
  await s.confirm(m.id, ['a1']);
  assert.deepEqual(host.calls[0], ['setValues', 'profile', { full_name: 'Nguyễn Văn A' }]);
  assert.equal(m.settled['a1'], 'ok');
});
test('cancel never writes to the form and tells the transport', async () => {
  const host = makeHost(), t = scripted(fillEnv({ full_name: 'A' }), env([{ type: 'text', text: 'đã hủy' }])), s = session(host, t);
  await s.send('x'); await s.cancel(last(s).id, ['a1']);
  assert.equal(host.calls.length, 0);
  assert.equal(t.sent[1].event.type, 'confirm');
  assert.equal(t.sent[1].event.decision, 'cancel');
});
test('a confirmation cannot be replayed, and forged ids are ignored', async () => {
  const host = makeHost(), s = session(host, scripted(fillEnv({ full_name: 'A' }), env([{ type: 'text', text: '1' }]), env([{ type: 'text', text: '2' }])));
  await s.send('x'); const m = last(s);
  await s.confirm(m.id, ['nope']);                              // not an id of any confirm block
  assert.equal(host.calls.length, 0);
  await s.confirm(m.id, ['a1']); await s.confirm(m.id, ['a1']);
  assert.equal(host.calls.filter(c => c[0] === 'setValues').length, 1);
});
test('actions without requires_confirm (goto_step) run immediately', async () => {
  const host = makeHost(), s = session(host, scripted(env([{ type: 'text', text: 'đi' }], [{ id: 'g', type: 'goto_step', form_id: 'profile', step: 2 }])));
  await s.send('x');
  assert.deepEqual(host.calls, [['goto', 'profile', 2]]);
});

/* ---------------------------------------------------------------- bad responses never act */
test('an invalid envelope becomes an error block and runs no action', async () => {
  const host = makeHost(), bad = env([{ type: 'html', html: '<img onerror=alert(1)>' }], [{ id: 'g', type: 'goto_step', form_id: 'profile', step: 2 }]);
  const s = session(host, scripted(bad));
  await s.send('x');
  assert.equal(last(s).env.blocks[0].type, 'error');
  assert.equal(last(s).env.blocks[0].code, 'invalid_output');
  assert.equal(host.calls.length, 0);
});
test('a response that invents a field is rejected before anything runs', async () => {
  const host = makeHost(), s = session(host, scripted(fillEnv({ salary: '9' })));
  await s.send('x');
  assert.equal(last(s).env.blocks[0].code, 'invalid_output');
  assert.equal(last(s).env.actions.length, 0);
});
test('a transport failure shows a retryable error, and retry resends the same input', async () => {
  const host = makeHost(); let fail = true;
  const t = { async send(i) { if (fail) { fail = false; throw new Error('503'); } return env([{ type: 'text', text: `echo ${i.text}` }]); } };
  const s = session(host, t);
  await s.send('xin chào');
  assert.equal(last(s).env.blocks[0].code, 'llm_unavailable');
  assert.equal(last(s).env.blocks[0].retryable, true);
  await s.retry();
  assert.equal(last(s).env.blocks[0].text, 'echo xin chào');
});

/* ---------------------------------------------------------------- host errors flow back */
test('fill errors from the host are reported back to the transport', async () => {
  const host = makeHost(), t = scripted(fillEnv({ phone: 'bad' }), env([{ type: 'text', text: 'sửa nhé' }])), s = session(host, t);
  await s.send('x'); const m = last(s); await s.confirm(m.id, ['a1']);
  assert.equal(m.settled['a1'], 'failed');
  const r = t.sent[1].event.results[0];
  assert.equal(r.ok, false);
  assert.deepEqual(r.errors, [{ field_key: 'phone', message: 'Số điện thoại gồm 10 chữ số' }]);
});
test('a host that refuses (not editable) yields an error result, not a crash', async () => {
  const host = makeHost({ editable: false }), x = new ActionExecutor(host.adapter);
  const r = await x.run({ id: 'a', type: 'fill_fields', form_id: 'profile', values: { full_name: 'A' } });
  assert.equal(r.ok, false);
  assert.match(r.error, /chỉnh sửa/);
});
test('the context sent to the transport carries current values and missing required fields', async () => {
  const host = makeHost(); host.values.full_name = 'A';
  const t = scripted(env([{ type: 'text', text: 'ok' }])), s = session(host, t);
  await s.send('hi');
  assert.deepEqual(t.sent[0].context.missing_required, ['dob', 'gender', 'card_no']);
  assert.equal(t.sent[0].context.current_values.full_name, 'A');
});

/* ---------------------------------------------------------------- end to end with the mock transport */
test('mock transport: text -> proposal -> confirm -> form filled -> progress', async () => {
  const host = makeHost(), s = session(host, createMockTransport(host.adapter, { delay: 0 }));
  await s.send('Tôi tên là nguyễn văn a, sinh ngày 12/03/1985, giới tính nam, số điện thoại 0912345678');
  const m = last(s), types = m.env.blocks.map(b => b.type);
  assert.deepEqual(types, ['text', 'field_proposal', 'confirm']);
  assert.deepEqual(m.env.actions[0].values, { full_name: 'Nguyễn Văn A', dob: '1985-03-12', gender: 'Nam', phone: '0912345678' });
  assert.equal(host.calls.length, 0);
  await s.confirm(m.id, ['a_fill']);
  assert.deepEqual(host.values, m.env.actions[0].values);
  const follow = last(s);
  assert.deepEqual(follow.env.blocks.map(b => b.type), ['text', 'progress', 'guide_step']);
  assert.deepEqual(follow.env.blocks[2].field_keys, ['card_no']);
});
test('mock transport: guided question -> answer chip -> proposal', async () => {
  const host = makeHost(), s = session(host, createMockTransport(host.adapter, { delay: 0 }));
  host.values.full_name = 'A'; host.values.dob = '1990-01-01';
  await s.send('điền hồ sơ');
  const q = last(s).env.blocks.find(b => b.type === 'question');
  assert.equal(q.field_key, 'gender');
  assert.deepEqual(q.options.map(o => o.value), ['Nam', 'Nữ']);
  assert.deepEqual(host.calls, [['goto', 'profile', 1]], 'guidance moves the user to the right step');
  await s.choose(last(s).id, { label: 'Nữ', value: 'Nữ', field_key: 'gender', form_id: 'profile' });
  assert.deepEqual(last(s).env.actions[0].values, { gender: 'Nữ' });
});
test('mock transport: submit is refused while required fields are missing, then confirmed when complete', async () => {
  const host = makeHost(), s = session(host, createMockTransport(host.adapter, { delay: 0 }));
  await s.send('nộp hồ sơ');
  assert.ok(last(s).env.blocks.some(b => b.type === 'progress'));
  assert.equal(last(s).env.actions.length, 0);
  Object.assign(host.values, { full_name: 'A', dob: '1990-01-01', gender: 'Nam', card_no: '123' });
  await s.send('nộp hồ sơ');
  const m = last(s);
  assert.equal(m.env.actions[0].type, 'submit_form');
  assert.equal(host.calls.filter(c => c[0] === 'submit').length, 0, 'not submitted before the user confirms');
  await s.confirm(m.id, ['a_submit']);
  assert.equal(host.calls.filter(c => c[0] === 'submit').length, 1);
  assert.match(last(s).env.blocks[0].text, /đã được gửi/);
});
test('mock transport asks the user to open the form first when it is not editable', async () => {
  const host = makeHost({ editable: false }), s = session(host, createMockTransport(host.adapter, { delay: 0 }));
  await s.send('Tôi tên là A');
  assert.match(last(s).env.blocks[0].text, /mở phiếu/);
  assert.equal(last(s).env.actions.length, 0);
});
