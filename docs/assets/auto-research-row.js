/* MyAlpha 今日研究 — one homepage row (#133 6109957428 P0-3).
 * Reads research/auto_research_digest.json (built from the append-only shadow journal) and shows
 * 最新交易日 | 新增 | 失效 | 弃权 | 更新时间 | 查看详情, with a state badge:
 *   正常 ok       research covers the market session the page shows
 *   待运行 pending one session behind, within the normal post-close run window
 *   陈旧 stale     behind beyond that window
 *   失败 failed    digest unreadable, or the research step failed after its last success
 * The detail view lists, per active hypothesis: stance, record date, supporting / opposing evidence with source and
 * as-of, invalidation conditions, next review, inputs and annotations. Shadow research hints only — never orders. */
(function (root) {
  var STATE = { ok: '正常', pending: '待运行', stale: '陈旧', failed: '失败' };
  var STANCE = { bullish: '偏多', bearish: '偏空', neutral: '中性', cannot_judge: '弃权' };
  var RUN_WINDOW_HOURS = 18; // US close (20:00 UTC in EDT, 21:00 UTC in EST) → the 12:35 UTC fallback run next day, plus margin

  // 16:00 America/New_York on that date, DST-aware (EDT 20:00Z / EST 21:00Z)
  function usCloseMs(d) {
    var fmt = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hour: '2-digit', hourCycle: 'h23' });
    for (var h = 20; h <= 21; h++) {
      var t = Date.parse(d + 'T' + h + ':00:00Z');
      if (Number(fmt.format(new Date(t))) === 16) return t;
    }
    return Date.parse(d + 'T21:00:00Z');
  }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  function computeState(d, pageMarketAsOf, now) {
    now = now || new Date();
    if (!d || typeof d !== 'object') return { key: 'failed', why: '研究摘要读取失败' };
    if (d.run_failure && d.run_failure.failed_after_last_success) return { key: 'failed', why: '最近一次自动研究运行失败（' + (d.run_failure.failed_at || '') + '）' };
    if (!d.latest_session) return { key: 'pending', why: '尚无研究记录' };
    if (!pageMarketAsOf || d.latest_session >= pageMarketAsOf) return { key: 'ok', why: '研究已覆盖页面所示交易日 ' + d.latest_session };
    var close = usCloseMs(pageMarketAsOf);
    var hours = (now.getTime() - close) / 3600000;
    if (hours >= 0 && hours < RUN_WINDOW_HOURS) return { key: 'pending', why: pageMarketAsOf + ' 收盘后的研究尚未运行（正常窗口内）' };
    return { key: 'stale', why: '研究停留在 ' + d.latest_session + '，页面行情已到 ' + pageMarketAsOf };
  }

  function fmtTime(iso) {
    if (!iso) return '-';
    var t = new Date(iso);
    if (isNaN(t)) return esc(iso);
    var p = function (n) { return (n < 10 ? '0' : '') + n; };
    return p(t.getMonth() + 1) + '/' + p(t.getDate()) + ' ' + p(t.getHours()) + ':' + p(t.getMinutes());
  }

  function evList(list, empty) {
    if (!list || !list.length) return '<li class="arr-muted">' + esc(empty) + '</li>';
    return list.map(function (e) {
      return '<li>' + esc(e.note || e.name) + ' <small>' + esc(e.source || '') + (e.as_of ? ' · 截至 ' + esc(e.as_of) : '') + '</small>' +
        (e.pre_sec_gate ? ' <em class="arr-flag">门禁前生成·待复核</em>' : '') + '</li>';
    }).join('');
  }

  function pct(v) { return v == null ? '-' : (v * 100).toFixed(1) + '%'; }

  // B1/B2 (#133 6185390674): historical experience stored in the record — informational only, never part of the judgment.
  function expHtml(eb) {
    if (!eb) return '';
    var head = '<h4>历史经验与可靠性依据 <small class="arr-muted">（Shadow · 仅供参考 · 不参与判断）</small></h4>';
    if (eb.status === 'unavailable') return head + '<p class="arr-meta arr-muted">unavailable：' + esc(eb.why || '该记录生成时尚无历史经验字段') + '</p>';
    var p = eb.precedents || {}, ea = eb.error_attribution || {}, rows = [];
    rows.push('<li>相似历史情境：' + (p.n ? esc(p.n) + ' 例（支持 ' + esc(p.supports) + ' / 冲突 ' + esc(p.conflicts) +
      '，60 日中位回报 ' + pct(p.median_return_60) + '，均为已成熟窗口）' : '无可用先例') + '</li>');
    rows.push('<li>本标的过去错误归因：' + (ea.symbol_cases_n ? esc(ea.symbol_cases_n) + ' 例 · ' +
      esc(Object.keys(ea.tags || {}).join('、')) + '（市场数据推断的假设，非因果）' : '无') + '</li>');
    var rel = eb.historical_reliability;
    if (Array.isArray(rel)) {
      rel.forEach(function (r) {
        rows.push('<li>财报后历史表现（' + esc(r.bucket || '') + '）：本标的 n=' + esc(r.symbol_n_20 == null ? '-' : r.symbol_n_20) +
          '，合并样本 n=' + esc(r.pooled_n_20 == null ? '-' : r.pooled_n_20) + '，20 日上涨比例 ' + pct(r.pooled_positive_rate_20) +
          (r.strength === 'descriptive' ? ' · <em class="arr-flag">样本 n&lt;' + esc(r.min_n) + '，仅描述性</em>' : '') + '</li>');
      });
    } else {
      rows.push('<li>财报后历史表现：unavailable</li>');
    }
    return head + '<ul class="arr-exp">' + rows.join('') + '</ul><p class="arr-meta arr-muted">证据 ' + esc(eb.evidence_id) +
      ' · 交易日 ' + esc(eb.session) + ' · 状态 ' + esc(eb.status) + ' · used_in_decision=false</p>';
  }

  function itemHtml(it) {
    var notes = (it.annotations || []).map(function (a) { return '<li>' + esc(a.note) + '</li>'; }).join('');
    return '<details class="arr-item"><summary><b>' + esc(it.symbol) + '</b> <span class="arr-stance st-' + esc(it.stance) + '">' +
      esc(STANCE[it.stance] || it.stance) + '</span><small>记录 ' + esc(it.research_date) + ' · 数据截至 ' + esc(it.market_as_of) +
      (it.new_this_session ? ' · 本交易日新增' : '') + '</small></summary>' +
      '<div class="arr-body">' +
      (it.pre_sec_gate ? '<p class="arr-flag-line">此假设生成于 SEC 财务质量门禁（#195/#196）之前，其中的基本面证据不作为当前证据。</p>' : '') +
      '<p class="arr-reason">' + esc(it.decision_reason) + '</p>' +
      '<div class="arr-cols"><div><h4>支持证据</h4><ul>' + evList(it.supporting, '无') + '</ul></div>' +
      '<div><h4>反方证据</h4><ul>' + evList(it.opposing, it.opposing_note || '无反方证据') + '</ul></div></div>' +
      '<h4>失效条件</h4><ul>' + (it.invalidation || []).map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul>' +
      '<p class="arr-meta">下次复核 ' + esc(it.next_review || '-') + ' · 输入来源：' + esc((it.inputs || []).join(', ')) +
      (it.unknowns && it.unknowns.length ? ' · 未知项：' + esc(it.unknowns.join('；')) : '') + '</p>' +
      expHtml(it.experience_basis) +
      (notes ? '<h4>追加注释</h4><ul class="arr-notes">' + notes + '</ul>' : '') +
      '<p class="arr-meta">' + esc(it.research_hint || '') + '</p></div></details>';
  }

  function render(el, d, st) {
    var c = (d && d.counts) || {};
    var n = function (v) { return v == null ? '-' : esc(v); };
    var html = '<div class="arr-line"><b class="arr-title">MyAlpha 今日研究</b>' +
      '<span class="arr-badge arr-' + st.key + '" title="' + esc(st.why) + '">' + STATE[st.key] + '</span>' +
      '<span>最新交易日 <b>' + n(d && d.latest_session) + '</b></span>' +
      '<span>新增 <b>' + n(c.new) + '</b></span><span>失效 <b>' + n(c.invalidated) + '</b></span>' +
      '<span>弃权 <b>' + n(c.abstained) + '</b></span>' +
      '<span>更新 ' + fmtTime(d && d.last_run && d.last_run.at) + '</span>' +
      (d ? '<button type="button" class="arr-toggle" aria-expanded="false">查看详情</button>' : '') + '</div>';
    if (d) {
      html += '<div class="arr-detail" hidden>' +
        '<p class="arr-muted">' + esc(st.why) + '。Shadow 研究提示，不是下单指令；由你自行决定。Learning UNPROVEN · 跨日复核 ' +
        n(c.revisited_cross_day) + '（仍有效 ' + n(c.still_valid) + ' / 立场变化 ' + n(c.superseded_cross_day) + ' / 到期复核 ' + n(c.review_due) + '）· 活动假设 ' + n(c.active) + '</p>' +
        ((d.invalidated || []).length ? '<h4>本交易日失效</h4><ul>' + d.invalidated.map(function (x) { return '<li><b>' + esc(x.symbol) + '</b> ' + esc(x.trigger || '') + '</li>'; }).join('') + '</ul>' : '') +
        ((d.abstained || []).length ? '<h4>弃权</h4><ul>' + d.abstained.map(function (x) { return '<li><b>' + esc(x.symbol) + '</b> ' + esc(x.reason || '') + '</li>'; }).join('') + '</ul>' : '') +
        '<h4>活动假设</h4>' + (d.items || []).map(itemHtml).join('') + '</div>';
    }
    el.innerHTML = html;
    el.setAttribute('data-state', st.key);
    var btn = el.querySelector('.arr-toggle'), det = el.querySelector('.arr-detail');
    if (btn && det) btn.addEventListener('click', function () {
      var open = det.hasAttribute('hidden');
      if (open) det.removeAttribute('hidden'); else det.setAttribute('hidden', '');
      btn.setAttribute('aria-expanded', String(open)); btn.textContent = open ? '收起详情' : '查看详情';
    });
  }

  // #133 6138793593 H-01: the compact 宏观事件与分批观察 row is loaded from here (static asset; no change to the
  // Daily-generated index.html template), with the same asset version as this script.
  function loadMacroEventRow() {
    try {
      if (document.getElementById('macroEventRowScript')) return;
      var me = document.querySelector('script[src*="auto-research-row.js"]');
      var v = me && /[?&]v=([^&]+)/.exec(me.getAttribute('src')) ? /[?&]v=([^&]+)/.exec(me.getAttribute('src'))[1] : '';
      var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'assets/macro-event-row.css?v=' + v;
      document.head.appendChild(css);
      var s = document.createElement('script'); s.id = 'macroEventRowScript'; s.src = 'assets/macro-event-row.js?v=' + v;
      document.body.appendChild(s);
    } catch (e) { /* the research row never fails because of the macro row */ }
  }

  // Owner 2026-11-25: the 策略模拟（纸面）row is loaded the same way (static asset, no template change)
  function loadSimCard() {
    try {
      if (document.getElementById('simCardScript')) return;
      var me = document.querySelector('script[src*="auto-research-row.js"]');
      var v = me && /[?&]v=([^&]+)/.exec(me.getAttribute('src')) ? /[?&]v=([^&]+)/.exec(me.getAttribute('src'))[1] : '';
      var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'assets/sim-card.css?v=' + v;
      document.head.appendChild(css);
      var s = document.createElement('script'); s.id = 'simCardScript'; s.src = 'assets/sim-card.js?v=' + v;
      document.body.appendChild(s);
    } catch (e) { /* the research row never fails because of the simulation row */ }
  }

  // S4-3 (Owner 2026-11-21): 今日面板 new homepage, opt-in while on trial; loaded the same way (no template change)
  function loadTodayPanel() {
    try {
      if (document.getElementById('todayPanelScript')) return;
      var me = document.querySelector('script[src*="auto-research-row.js"]');
      var v = me && /[?&]v=([^&]+)/.exec(me.getAttribute('src')) ? /[?&]v=([^&]+)/.exec(me.getAttribute('src'))[1] : '';
      var css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'assets/today-panel.css?v=' + v;
      document.head.appendChild(css);
      var s = document.createElement('script'); s.id = 'todayPanelScript'; s.src = 'assets/today-panel.js?v=' + v;
      document.body.appendChild(s);
    } catch (e) { /* the research row never fails because of the today panel */ }
  }

  function init() {
    loadMacroEventRow();
    loadSimCard();
    loadTodayPanel();
    var el = document.getElementById('autoResearchRow');
    if (!el || typeof fetch !== 'function') return;
    var marketAsOf = el.getAttribute('data-market-as-of') || '';
    var get = function (u) { return fetch(u + '?v=' + Date.now(), { cache: 'no-store' }).then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); }); };
    // failure state comes from the digest itself (Daily rebuilds it right after writing a failure marker);
    // module_failures.json is event-only and normally absent, so it is never requested here (no 404 noise)
    get('research/auto_research_digest.json')
      .then(function (d) { render(el, d, computeState(d, marketAsOf)); })
      .catch(function () { render(el, null, computeState(null, marketAsOf)); });
  }

  root.MAVAutoResearchRow = { _test: { computeState: computeState, esc: esc, itemHtml: itemHtml } };
  if (typeof document !== 'undefined' && document.addEventListener) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
  }
})(typeof window !== 'undefined' ? window : globalThis);
