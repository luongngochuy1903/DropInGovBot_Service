/* Demo transport: answers locally so the widget can be seen working before a gateway exists. It understands nothing:
 * it only echoes what it received in a text block and a table. Same contract as the HTTP transport:  send({ inputs }) -> envelope. */
const sleep = ms => new Promise(r => setTimeout(r, ms));

export function createDemoTransport({ delay = 350 } = {}) {
  let n = 0;
  return {
    async send({ inputs }) {
      await sleep(delay);
      const parts = Array.isArray(inputs) ? inputs : [];
      return {
        v: 1, turn_id: `demo_${++n}`, meta: { language: 'vi' },
        blocks: [
          { type: 'text', text: '[Chế độ demo] Chưa kết nối gateway nên tôi chỉ nhắc lại những gì đồng chí gửi.' },
          { type: 'table', title: 'Nội dung đã nhận', columns: ['Loại', 'Nội dung'], rows: parts.map(p => [String(p.type), String(p.text ?? '').slice(0, 500)]) },
        ],
      };
    },
  };
}
