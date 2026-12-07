// S4-3 (Owner 2026-11-21): 今日面板 — headline per mode, cards keep risk and folded evidence, escaping,
// new homepage is the default (Owner 2026-12-07), no order wording in the panel's own text. Fixtures are labelled as fixtures.
const assert = require('assert');
require('../docs/assets/today-panel.js');
const T = globalThis.MAVTodayPanel._test;

assert.strictEqual(T.DEFAULT_NEW, true, 'new homepage is the default (Owner, 2026-12-07); the chip and ?home=old still switch back');

// unreadable file -> cannot judge, never a silent blank
const none = T.panelHtml(null);
assert(none.includes('今天无法判断') && none.includes('读不到'));

const calm = T.panelHtml({ mode: 'NO_ACTION', session: '2026-11-30', headline_zh: 'FIXTURE 今天无需操作：核心未到新档位',
  actions: [], data_trust: { blocked: [] }, hold_zh: 'FIXTURE QQQM 仍在一级；VGT 仍在一级',
  watch: { items: [{ title_zh: 'FIXTURE 黄金第4档' }, { title_zh: 'FIXTURE 变盘清单' }] } });
assert(calm.includes('今天无需操作') && calm.includes('tp-calm') && calm.includes('数据截至美东 11/30 收盘') && calm.includes('数据可信'));
assert(calm.includes('<li>FIXTURE QQQM 仍在一级</li><li>VGT 仍在一级</li>') && !calm.includes('tp-sub">今天无需操作') && calm.includes('观察 2 项（不用操作）') && !calm.includes('tp-card'));
assert(calm.includes('不是买卖指令'));

const card = (i) => ({ title_zh: 'FIXTURE 提醒 ' + i, reason_zh: '原因', position_zh: '位置', invalidation_zh: '回到一级',
  counter_evidence_zh: '历史上二级之后还可能再跌', certainty_zh: '规则提醒', evidence: [{ source: 'core_tier_alert', as_of: '2026-11-30' }] });
const act = T.panelHtml({ mode: 'ACTION', session: '2026-11-30', actions: [card(1), card(2), card(3)],
  overflow: { count: 1 }, data_trust: { blocked: ['tqqq_x2'] } });
assert(act.includes('今天有 3 条需要你看的提醒') && act.includes('tp-act'));
assert.strictEqual((act.match(/class="tp-card"/g) || []).length, 3);
assert(act.includes('什么情况结束：</b>回到一级') && act.includes('要注意：</b>历史上二级之后还可能再跌'));
assert(act.includes('<details class="tp-evidence"><summary>依据（规则提醒）') && act.includes('core_tier_alert（截至 2026-11-30）'));
assert(act.includes('另有 1 条') && act.includes('1 项数据未更新'));

const blk = T.panelHtml({ mode: 'CANNOT_JUDGE', session: '2026-11-30', actions: [], data_trust: { blocked: ['a', 'b'] } });
assert(blk.includes('今天无法判断') && blk.includes('tp-block') && blk.includes('2 项数据未更新'));
assert(T.panelHtml({ mode: 'WEIRD' }).includes('今天无法判断'));

// escaping
const x = T.cardHtml({ title_zh: '<img src=x onerror=alert(1)>', evidence: [{ source: '"><script>' }] }, 0);
assert(!x.includes('<img') && !x.includes('<script>') && x.includes('&lt;img'));
assert.strictEqual(T.esc(null), '');

// chip wording
assert(T.chipHtml(true).includes('新版首页（试用中）') && T.chipHtml(true).includes('切回旧版'));
assert(T.chipHtml(false).includes('试用新版首页'));

// the panel's own text never gives an order or an amount
for (const h of [calm, act, blk, none, T.chipHtml(true), T.chipHtml(false)]) {
  for (const w of ['立即买入', '立即卖出', '下单', '股数', '买入金额']) assert(!h.includes(w), w);
}
console.log('today_panel tests OK');
