/* CSS for the blocks (shared by the widget's shadow DOM and the gallery page) and for the widget chrome. */
export const BLOCK_CSS = `
.gb-text { align-self: flex-start; max-width: 92%; background: #fff; border-radius: 14px 14px 14px 4px; padding: 9px 12px; color: #1f2937; white-space: pre-wrap; }
.gb-card { background: #fff; border-radius: 12px; padding: 10px 12px; color: #1f2937; }
.gb-card.err { border-left: 4px solid #b91c1c; }
.gb-card.guide { border-left: 4px solid #d97706; background: #fffbeb; }
.gb-card.info { border-left: 4px solid #2563eb; }
.gb-h { font-weight: 600; }
.gb-sub { color: #374151; margin-top: 4px; }
.gb-row { display: grid; grid-template-columns: 1fr auto; gap: 2px 8px; padding: 6px 0; border-bottom: 1px dashed #e5e7eb; }
.gb-row span { color: #6b7280; font-size: 12px; }
.gb-row b { text-align: right; word-break: break-word; }
.gb-conf { grid-column: 1 / -1; font-style: normal; font-size: 11px; color: #15803d; }
.gb-conf.low { color: #b45309; }
.gb-opts { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.gb-chip { border: 1px solid #b91c1c; color: #b91c1c; background: #fff; border-radius: 999px; padding: 6px 13px; font: inherit; cursor: pointer; transition: background .15s, color .15s; }
.gb-chip:hover:not(:disabled) { background: #b91c1c; color: #fff; }
.gb-chip:focus-visible, .gb-btn:focus-visible { outline: 2px solid #1d4ed8; outline-offset: 2px; }
.gb-chip:disabled { opacity: .45; cursor: default; }
.gb-chip.soft { border-color: #e5e7eb; color: #6b7280; }
.gb-input { margin-top: 8px; border: 1px solid #e5e7eb; border-radius: 8px; padding: 7px 10px; color: #6b7280; display: flex; gap: 8px; }
.gb-input span { background: #f3f4f6; border-radius: 6px; padding: 0 6px; font-size: 12px; }
.gb-btns { display: flex; gap: 8px; justify-content: flex-end; margin-top: 10px; }
.gb-btn { border: 0; background: #b91c1c; color: #fff; border-radius: 8px; padding: 8px 15px; font: inherit; cursor: pointer; }
.gb-btn:hover { background: #991b1b; }
.gb-btn.ghost { background: #fff; color: #1f2937; border: 1px solid #e5e7eb; }
.gb-btn.ghost:hover { background: #f3f4f6; }
.gb-done { margin-top: 8px; font-weight: 600; color: #15803d; }
.gb-done.failed { color: #b91c1c; } .gb-done.cancelled { color: #6b7280; font-weight: 400; }
.gb-issue { padding: 6px 0; border-bottom: 1px dashed #e5e7eb; }
.gb-bar { height: 8px; background: #f3f4f6; border-radius: 99px; margin: 8px 0; overflow: hidden; }
.gb-bar i { display: block; height: 100%; background: #b91c1c; }
.gb-step { padding: 2px 0; } .gb-step span { display: inline-block; width: 18px; color: #6b7280; }
.gb-step.done span { color: #15803d; } .gb-step small { color: #6b7280; }
.gb-src { display: inline-block; margin-top: 8px; margin-right: 10px; color: #2563eb; font-size: 12px; }
.gb-status { align-self: flex-start; color: #fff; font-size: 13px; display: flex; align-items: center; gap: 8px; }
.gb-dots i { display: inline-block; width: 6px; height: 6px; margin-right: 3px; border-radius: 50%; background: #fff; opacity: .7; animation: gb-blink 1s infinite; }
.gb-dots i:nth-child(2) { animation-delay: .15s; } .gb-dots i:nth-child(3) { animation-delay: .3s; }
.gb-note { align-self: flex-start; color: #fecaca; font-size: 12px; }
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
.foot { flex: none; display: flex; gap: 8px; padding: 10px 12px; background: #fff; border-top: 1px solid #e5e7eb; }
.foot input { flex: 1; min-width: 0; border: 1px solid #d1d5db; border-radius: 999px; padding: 9px 14px; font: inherit; }
.foot input:focus { outline: 2px solid #b91c1c; outline-offset: 0; border-color: transparent; }
.send { border: 0; background: #b91c1c; color: #fff; border-radius: 999px; padding: 0 16px; font: inherit; font-weight: 600; cursor: pointer; }
.send:hover:not(:disabled) { background: #991b1b; } .send:disabled { opacity: .5; cursor: default; }
`;
