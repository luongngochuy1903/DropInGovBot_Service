/* Mock transport: stands in for the GovBot gateway during M1 (no LLM, no network).
 * It really reads what the user types ("tên là ..., sinh ngày 12/03/1985, số điện thoại 0912345678") and answers with
 * schema-valid envelopes built from the host's own form, so the whole flow can be demoed end to end.
 * M2/M3 replace this with an HTTP transport that has the same send() contract. */
import { empty, missingRequired, optionValues } from './core.js';

const sleep = ms => new Promise(r => setTimeout(r, ms));
const clean = s => String(s || '').replace(/^\d+\)\s*/, '');
const titleCase = s => s.replace(/(^|\s)(\p{L})/gu, (_, a, b) => a + b.toUpperCase());
const iso = (d, m, y) => `${y}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`;
const DMY = /(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})/;
const INPUT_OF = { text: 'text', textarea: 'textarea', select: 'select', radio: 'radio', multi: 'multi', date: 'date', month: 'month', time: 'time', check: 'check' };

export function createMockTransport(adapter, { delay = 450 } = {}) {
  let n = 0, pending = null;
  const env = (blocks, actions = []) => ({ v: 1, turn_id: `mock_${++n}`, blocks, actions, meta: { language: 'vi' } });
  const T = text => ({ type: 'text', text });
  const label = (form, k) => clean((form.fields.find(f => f.key === k) || {}).label || k);
  const fieldOf = (form, k) => form.fields.find(f => f.key === k);

  /* ---- reading the user's text */
  function extract(text, form) {
    const out = {}, has = k => !!fieldOf(form, k);
    let m;
    if (has('full_name') && (m = text.match(/(?:họ và tên|họ tên|tên)\s*(?:là|:)?\s*(\p{L}[\p{L} ]*?)(?=\s*(?:[,;.]|sinh|ngày|số|điện|cccd|giới|$))/iu))) out.full_name = titleCase(m[1].trim());
    if (has('dob') && (m = text.match(/(?:sinh ngày|ngày sinh|sinh)\s*:?\s*(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})/i))) out.dob = iso(m[1], m[2], m[3]);
    if (has('cccd') && (m = text.match(/(?:cccd|căn cước(?: công dân)?)\D{0,12}(\d{12})/i))) out.cccd = m[1];
    if (has('phone') && (m = text.match(/(?:số điện thoại|điện thoại|sđt|sdt)\D{0,8}(0\d{9})/i))) out.phone = m[1];
    if (has('gender') && (m = text.match(/giới tính\s*:?\s*(nam|nữ)/i))) out.gender = m[1][0].toUpperCase() + m[1].slice(1).toLowerCase();
    return out;
  }
  function coerce(fd, raw) {                                    // an answer typed for a pending question
    const t = raw.trim();
    if (fd.type === 'date') { const m = t.match(DMY); return m ? iso(m[1], m[2], m[3]) : null; }
    const opts = optionValues(fd);
    if (opts.length && (fd.type === 'select' || fd.type === 'radio')) return opts.find(o => o.toLowerCase() === t.toLowerCase()) || null;
    return t || null;
  }

  /* ---- building replies */
  function fillTurn(form, values) {
    const items = Object.entries(values).map(([k, v]) => ({ field_key: k, value: v, confidence: 0.9, source: 'text', label: label(form, k) }));
    return env([
      T('Tôi đã nhận được thông tin. Đồng chí kiểm tra và xác nhận giúp:'),
      { type: 'field_proposal', form_id: form.id, items },
      { type: 'confirm', title: `Điền ${items.length} trường vào hồ sơ?`, summary: items.map(i => i.label).join(', ').slice(0, 1000), action_ids: ['a_fill'] },
    ], [{ id: 'a_fill', type: 'fill_fields', form_id: form.id, values }]);
  }
  function question(form, fd) {
    pending = { form_id: form.id, key: fd.key };
    const opts = optionValues(fd).slice(0, 100);
    const input = opts.length && ['select', 'radio', 'multi'].includes(fd.type) ? fd.type : (INPUT_OF[fd.type] && !['select', 'radio', 'multi'].includes(fd.type) ? INPUT_OF[fd.type] : 'text');
    const q = { type: 'question', form_id: form.id, field_key: fd.key, prompt: `Đồng chí cho tôi biết "${clean(fd.label)}":`, input };
    if (['select', 'radio', 'multi'].includes(input)) q.options = opts.map(o => ({ value: o, label: o }));
    return q;
  }
  function progress(form, values, prefix = '') {
    const steps = form.steps.map(s => { const miss = missingRequired(form, values, s.step); return { step: s.step, title: s.title, done: miss.length === 0, missing: miss.slice(0, 50) }; });
    const all = missingRequired(form, values), first = steps.find(s => !s.done);
    const blocks = [
      T(prefix + (all.length ? `Hồ sơ còn thiếu ${all.length} trường bắt buộc.` : 'Hồ sơ đã đủ thông tin bắt buộc.')),
      { type: 'progress', form_id: form.id, completed_steps: steps.filter(s => s.done).length, total_steps: Math.max(1, steps.length), missing_required: all.slice(0, 100), steps },
    ];
    if (first) blocks.push({ type: 'guide_step', form_id: form.id, step: first.step, title: first.title, instruction: `Đồng chí nhập: ${first.missing.map(k => label(form, k)).join(', ')}.`.slice(0, 500), field_keys: first.missing });
    else blocks.push({ type: 'choice', prompt: 'Đồng chí muốn nộp hồ sơ luôn không?', options: [{ value: 'submit', label: 'Nộp hồ sơ' }, { value: 'later', label: 'Để sau' }] });
    return env(blocks);
  }
  const notEditable = ctx => (ctx.editable === false
    ? env([T('Đồng chí hãy mở phiếu cập nhật hồ sơ (Thông tin đảng viên → mở hoặc tạo phiếu) rồi nhắn lại, tôi sẽ điền giúp.')]) : null);

  function askNext(form, values, ctx) {
    const blocked = notEditable(ctx); if (blocked) return blocked;
    const missing = missingRequired(form, values);
    if (!missing.length) return progress(form, values);
    const fd = fieldOf(form, missing[0]);
    return env([T(`Hồ sơ còn thiếu ${missing.length} trường bắt buộc. Ta bắt đầu từ trường đầu tiên nhé.`), question(form, fd)],
      [{ id: 'a_go', type: 'goto_step', form_id: form.id, step: fd.step }]);
  }
  function submitTurn(form, values, ctx) {
    const blocked = notEditable(ctx); if (blocked) return blocked;
    if (missingRequired(form, values).length) return progress(form, values, 'Chưa nộp được vì hồ sơ còn thiếu thông tin. ');
    return env([T('Hồ sơ đã đủ thông tin bắt buộc.'),
      { type: 'confirm', title: 'Nộp hồ sơ ngay?', action_ids: ['a_submit'], confirm_label: 'Nộp hồ sơ', cancel_label: 'Chưa nộp' }],
    [{ id: 'a_submit', type: 'submit_form', form_id: form.id }]);
  }
  function afterAction(form, results) {
    const failed = results.filter(r => !r.ok);
    if (failed.length) {
      const issues = failed.flatMap(r => (r.errors || []).map(x => (x.step ? { field_key: x.field_key, step: x.step, message: x.message } : { field_key: x.field_key, message: x.message })));
      const blocks = [T('Chưa thực hiện được. Còn vài điểm cần sửa:')];
      if (issues.length) blocks.push({ type: 'validation_issues', form_id: form.id, issues: issues.slice(0, 50) });
      else blocks.push(T(failed.map(r => r.error).filter(Boolean).join(' ') || 'Có lỗi xảy ra, đồng chí thử lại nhé.'));
      return env(blocks);
    }
    if (results.some(r => r.type === 'submit_form')) return env([T('Hồ sơ đã được gửi phê duyệt. Cảm ơn đồng chí!')]);
    return progress(form, adapter.getValues(form.id), 'Đã điền xong. ');
  }
  const fallback = () => env([T('Tôi chưa hiểu rõ ý đồng chí. Đồng chí muốn làm gì?'),
    { type: 'choice', prompt: 'Chọn một việc:', options: [{ value: 'fill', label: 'Điền hồ sơ' }, { value: 'progress', label: 'Xem tiến độ' }, { value: 'submit', label: 'Nộp hồ sơ' }] }]);

  async function reply({ text = '', event, context = {} }) {
    const forms = adapter.describeForms().forms, form = forms.find(f => f.id === context.form_id) || forms[0];
    if (!form) return env([T('Ứng dụng chưa cung cấp biểu mẫu nào để tôi hỗ trợ.')]);
    const values = adapter.getValues(form.id);
    if (event && event.type === 'confirm') return env([T('Đã hủy, tôi chưa thay đổi gì trong hồ sơ.')]);
    if (event && event.type === 'action_result') return afterAction(form, event.results);
    if (event && event.type === 'answer') { pending = null; return notEditable(context) || fillTurn(form, { [event.field_key]: event.value }); }

    const t = text.toLowerCase(), found = extract(text, form);
    if (Object.keys(found).length) { pending = null; return notEditable(context) || fillTurn(form, found); }
    if (/nộp|gửi hồ sơ|hoàn tất|gửi phê duyệt/.test(t)) return submitTurn(form, values, context);
    if (/tiến độ|còn thiếu|thiếu gì|kiểm tra/.test(t)) return progress(form, values);
    if (/điền|cập nhật|bắt đầu/.test(t)) return askNext(form, values, context);
    if (pending && text.trim()) {
      const fd = fieldOf(form, pending.key), v = fd && coerce(fd, text);
      if (v !== null && v !== undefined && !empty(v)) { pending = null; return notEditable(context) || fillTurn(form, { [fd.key]: v }); }
      return env([T('Giá trị này chưa phù hợp với trường đang hỏi. Đồng chí nhập lại giúp nhé.'), question(form, fd)]);
    }
    if (/chào|hello|^hi\b|giúp/.test(t)) return env([T('Chào đồng chí, tôi có thể giúp điền hồ sơ, xem tiến độ hoặc nộp hồ sơ.')]);
    return fallback();
  }

  return { async send(input) { await sleep(delay); return reply(input); } };
}
