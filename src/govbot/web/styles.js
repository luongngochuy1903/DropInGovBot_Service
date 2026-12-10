/* CSS for the blocks (shared by the widget's shadow DOM and the gallery page) and for the widget chrome. */
export const BLOCK_CSS = `
.gb-text { align-self: flex-start; max-width: 92%; background: #fff; border-radius: 14px 14px 14px 4px; padding: 9px 12px; color: #1f2937; white-space: pre-wrap; }
.gb-card { background: #fff; border-radius: 12px; padding: 10px 12px; color: #1f2937; }
.gb-card.err { border-left: 4px solid #b91c1c; }
.gb-h { font-weight: 600; }
.gb-sub { color: #374151; margin-top: 4px; }
.gb-tablewrap { overflow-x: auto; margin-top: 6px; }
.gb-table { border-collapse: collapse; width: 100%; font-size: 13px; }
.gb-table th { text-align: left; color: #6b7280; font-weight: 600; font-size: 12px; border-bottom: 2px solid #e5e7eb; padding: 4px 8px 4px 0; white-space: nowrap; }
.gb-table td { padding: 6px 8px 6px 0; border-bottom: 1px dashed #e5e7eb; vertical-align: top; word-break: break-word; }
.gb-table tr:last-child td { border-bottom: 0; }
.gb-btns { display: flex; gap: 8px; justify-content: flex-end; margin-top: 10px; }
.gb-btn { border: 0; background: #b91c1c; color: #fff; border-radius: 8px; padding: 8px 15px; font: inherit; cursor: pointer; }
.gb-btn:hover { background: #991b1b; }
.gb-btn:focus-visible { outline: 2px solid #1d4ed8; outline-offset: 2px; }
.gb-btn.ghost { background: #fff; color: #1f2937; border: 1px solid #e5e7eb; }
.gb-btn.ghost:hover { background: #f3f4f6; }
.gb-status { align-self: flex-start; color: #fff; font-size: 13px; display: flex; align-items: center; gap: 8px; }
.gb-dots i { display: inline-block; width: 6px; height: 6px; margin-right: 3px; border-radius: 50%; background: #fff; opacity: .7; animation: gb-blink 1s infinite; }
.gb-dots i:nth-child(2) { animation-delay: .15s; } .gb-dots i:nth-child(3) { animation-delay: .3s; }
@keyframes gb-blink { 0%, 80%, 100% { opacity: .25; } 40% { opacity: 1; } }
`;

export const WIDGET_CSS = `
:host { position: var(--gb-position, fixed); inset: 0; z-index: 60; pointer-events: none; font: 14px/1.5 system-ui, "Segoe UI", Roboto, sans-serif; color: #1f2937; }
* { box-sizing: border-box; }
.fab { pointer-events: auto; position: absolute; right: var(--gb-right, 14px); bottom: var(--gb-bottom, 84px); width: 56px; height: 56px; border-radius: 50%; border: 2px solid #fff; cursor: pointer;
  background: linear-gradient(135deg, #7a1f3d, #b91c1c); color: #fff; font-size: 27px; line-height: 1; box-shadow: 0 8px 22px rgba(122, 31, 61, .55); transition: transform .15s; }
.fab:hover { transform: scale(1.07); }
.fab:focus-visible, .x:focus-visible, .send:focus-visible { outline: 2px solid #1d4ed8; outline-offset: 2px; }
.fab[hidden] { display: none; }
.panel { pointer-events: auto; position: absolute; left: 0; right: 0; bottom: 0; height: 80%; display: flex; flex-direction: column; background: #3b1d4a;
  border-radius: 18px 18px 0 0; box-shadow: 0 -10px 30px rgba(0, 0, 0, .35); overflow: hidden;
  transform: translateY(104%); visibility: hidden; transition: transform .26s ease, visibility 0s .26s; }
.panel.open { transform: none; visibility: visible; transition: transform .26s ease; }
.head { flex: none; display: flex; align-items: center; gap: 10px; padding: 11px 14px; color: #fff; background: linear-gradient(135deg, #5b1736, #a31d2b); }
.head .ava { font-size: 22px; } .head b { font-size: 15px; display: block; line-height: 1.1; } .head small { opacity: .8; font-size: 11px; }
.head .t { flex: 1; }
.x { border: 0; background: rgba(255, 255, 255, .18); color: #fff; width: 30px; height: 30px; border-radius: 50%; cursor: pointer; font-size: 14px; }
.x:hover { background: rgba(255, 255, 255, .3); }
.msgs { flex: 1; min-height: 0; overflow-y: auto; padding: 12px; display: flex; flex-direction: column; gap: 10px; scroll-behavior: smooth;
  background: radial-gradient(circle at 20% 0%, #7a1f3d 0%, transparent 55%), radial-gradient(circle at 90% 100%, #4c1d95 0%, transparent 50%), #2a1238; }
.m { display: flex; flex-direction: column; gap: 8px; max-width: 96%; }
.m.u { align-self: flex-end; align-items: flex-end; }
.m.u span { background: #fde68a; color: #422006; border-radius: 14px 14px 4px 14px; padding: 8px 12px; white-space: pre-wrap; word-break: break-word; }
.m.b { align-self: flex-start; align-items: flex-start; width: 100%; }
.m.b > .gb-card { width: 100%; }
.foot { flex: none; display: flex; flex-wrap: wrap; gap: 8px; padding: 10px 12px; background: #fff; border-top: 1px solid #e5e7eb; }
.foot input { flex: 1; min-width: 0; border: 1px solid #d1d5db; border-radius: 999px; padding: 9px 14px; font: inherit; }
.foot input:focus { outline: 2px solid #b91c1c; outline-offset: 0; border-color: transparent; }
.chips { flex-basis: 100%; display: flex; flex-wrap: wrap; gap: 6px; }
.chips[hidden] { display: none; }
.chip { display: inline-flex; align-items: center; gap: 6px; max-width: 100%; background: #fef3c7; color: #422006; border-radius: 999px; padding: 3px 4px 3px 10px; font-size: 12px; }
.chip button { border: 0; background: rgba(0, 0, 0, .12); border-radius: 50%; width: 18px; height: 18px; line-height: 18px; padding: 0; cursor: pointer; font-size: 10px; }
.attach { border: 1px solid #d1d5db; background: #fff; border-radius: 999px; width: 38px; flex: none; cursor: pointer; font-size: 16px; }
.attach:hover:not(:disabled) { background: #f3f4f6; } .attach:disabled { opacity: .5; cursor: default; }
.send { border: 0; background: #b91c1c; color: #fff; border-radius: 999px; padding: 0 16px; font: inherit; font-weight: 600; cursor: pointer; }
.send:hover:not(:disabled) { background: #991b1b; } .send:disabled { opacity: .5; cursor: default; }
`;
