/* S4-3 今日面板（新版首页，试用中）— Owner 2026-11-21 / 11-25.
 * Reads research/today_actions.json (the single referee output, also used by the TG morning brief) and shows, at the
 * top of the overview tab: one headline (今天无需操作 / 今天有 N 条提醒 / 无法判断), the data date, at most 3 cards
 * in plain Chinese (reason, what would end it, the counter-evidence; evidence folded), a one-line hold summary and
 * the folded watch list. The rest of the old overview is folded below, never deleted.
 * Opt-in while on trial: a chip switches between the new and the old homepage (localStorage, or ?home=new|old).
 * Default stays the old homepage until the Owner confirms (charter: switching the homepage default is Owner-approved).
 * Reminders and research hints only: never an order, never an amount. */
(function (root) {
  var KEY = 'myalpha.home.v2';
  var DEFAULT_NEW = true;    // Owner confirmed the new homepage as default (2026-12-07); old one stays one tap away

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function getPref() {
    try {
      var m = /[?&]home=(new|old)/.exec(root.location && root.location.search || '');
      if (m) { root.localStorage && root.localStorage.setItem(KEY, m[1]); return m[1] === 'new'; }
      var v = root.localStorage && root.localStorage.getItem(KEY);
      if (v === 'new') return true;
      if (v === 'old') return false;
    } catch (e) { /* storage blocked: fall back to the default */ }
    return DEFAULT_NEW;
  }
  function setPref(on) { try { root.localStorage && root.localStorage.setItem(KEY, on ? 'new' : 'old'); } catch (e) { /* ignore */ } }

  var MODE = {
    NO_ACTION: { cls: 'tp-calm', icon: '✓', lead: '今天无需操作' },
    ACTION: { cls: 'tp-act', icon: '!', lead: '今天有需要你看的提醒' },
    CANNOT_JUDGE: { cls: 'tp-block', icon: '?', lead: '今天无法判断' }
  };

  function dateZh(d) { return d ? String(d).slice(5).replace('-', '/') : '-'; }

  function cardHtml(c, i) {
    var ev = (c.evidence || []).map(function (e) {
      return '<li>' + esc(e.source) + (e.as_of ? '（截至 ' + esc(e.as_of) + '）' : '') + '</li>';
    }).join('');
    return '<article class="tp-card">' +
      '<div class="tp-card-head"><span class="tp-num">' + (i + 1) + '</span><h3>' + esc(c.title_zh) + '</h3></div>' +
      (c.reason_zh ? '<p class="tp-reason">' + esc(c.reason_zh) + '</p>' : '') +
      (c.position_zh ? '<p class="tp-line"><b>现在位置：</b>' + esc(c.position_zh) + '</p>' : '') +
      (c.invalidation_zh ? '<p class="tp-line"><b>什么情况结束：</b>' + esc(c.invalidation_zh) + '</p>' : '') +
      (c.counter_evidence_zh ? '<p class="tp-line tp-risk"><b>要注意：</b>' + esc(c.counter_evidence_zh) + '</p>' : '') +
      '<details class="tp-evidence"><summary>依据（' + esc(c.certainty_zh || '规则提醒，方法未验证') + '）</summary><ul>' + ev + '</ul></details>' +
      '</article>';
  }

  function panelHtml(d) {
    if (!d || !d.mode) {
      return '<div class="tp-head tp-block"><span class="tp-icon">?</span><div><h2>今天无法判断</h2>' +
        '<p class="tp-sub">今日结果文件暂时读不到，请看下方原首页内容或稍后刷新。</p></div></div>';
    }
    var m = MODE[d.mode] || MODE.CANNOT_JUDGE;
    var acts = d.actions || [];
    var trust = d.data_trust || {};
    var blocked = (trust.blocked || []).length;
    var head = '<div class="tp-head ' + m.cls + '"><span class="tp-icon">' + m.icon + '</span><div>' +
      '<h2>' + esc(d.mode === 'ACTION' ? '今天有 ' + acts.length + ' 条需要你看的提醒' : m.lead) + '</h2>' +
      '<p class="tp-sub">' + esc(String(d.headline_zh || '').replace(/^今天无需操作[：:]\s*/, '')) + '</p>' +
      '<p class="tp-asof">数据截至美东 ' + esc(dateZh(d.session)) + ' 收盘' +
      (blocked ? ' · <span class="tp-warn">' + blocked + ' 项数据未更新</span>' : ' · 数据可信') + '</p></div></div>';
    var cards = acts.length ? '<div class="tp-cards">' + acts.map(cardHtml).join('') + '</div>' : '';
    var more = (d.overflow && d.overflow.count) ? '<p class="tp-more">另有 ' + d.overflow.count + ' 条较高优先级事项，见下方原首页内容。</p>' : '';
    // one line per holding: the referee joins them with ；, which reads as one long sentence on a phone
    var hl = String(d.hold_zh || '').split(/[；;]\s*/).filter(Boolean);
    var hold = hl.length ? '<div class="tp-hold"><b>持有：</b><ul>' +
      hl.map(function (x) { return '<li>' + esc(x) + '</li>'; }).join('') + '</ul></div>' : '';
    var w = (d.watch && d.watch.items) || [];
    var watch = w.length ? '<details class="tp-watch"><summary>观察 ' + w.length + ' 项（不用操作）</summary><ul>' +
      w.map(function (x) { return '<li>' + esc(x.title_zh) + '</li>'; }).join('') + '</ul></details>' : '';
    var note = '<p class="tp-note">提醒和研究提示，不是买卖指令；是否操作、操作多少由你决定。</p>';
    return head + cards + more + hold + watch + note;
  }

  function chipHtml(on) {
    return '<div class="tp-switch">' + (on ? '新版首页（试用中）' : '旧版首页') +
      '<button type="button" class="tp-toggle">' + (on ? '切回旧版' : '试用新版首页') + '</button></div>';
  }

  function fold(tab, panel) {
    if (tab.querySelector('.tp-legacy')) return;
    var det = document.createElement('details');
    det.className = 'tp-legacy';
    det.innerHTML = '<summary>更多内容（原首页）</summary>';
    var kids = Array.prototype.slice.call(tab.children).filter(function (n) { return n !== panel && !n.classList.contains('tp-switch'); });
    kids.forEach(function (n) { det.appendChild(n); });
    tab.appendChild(det);
  }
  function unfold(tab) {
    var det = tab.querySelector('.tp-legacy');
    if (!det) return;
    Array.prototype.slice.call(det.children).forEach(function (n) { if (n.tagName !== 'SUMMARY') tab.appendChild(n); });
    det.remove();
  }

  function apply(tab, on, data) {
    var chip = tab.querySelector('.tp-switch');
    if (!chip) { chip = document.createElement('div'); tab.insertBefore(chip, tab.firstChild); }
    chip.outerHTML = chipHtml(on);
    chip = tab.querySelector('.tp-switch');
    var panel = document.getElementById('todayPanel');
    if (on) {
      if (!panel) {
        panel = document.createElement('section');
        panel.id = 'todayPanel'; panel.className = 'tp-panel'; panel.setAttribute('aria-label', '今日面板');
        chip.parentNode.insertBefore(panel, chip.nextSibling);
      }
      panel.innerHTML = panelHtml(data);
      fold(tab, panel);
    } else {
      if (panel) panel.remove();
      unfold(tab);
    }
    chip.querySelector('.tp-toggle').addEventListener('click', function () {
      setPref(!on); apply(tab, !on, data);
    });
  }

  function init() {
    if (typeof document === 'undefined' || typeof fetch !== 'function') return;
    var tab = document.getElementById('tab-overview');
    if (!tab || tab.querySelector('.tp-switch')) return;
    var on = getPref();
    fetch('research/today_actions.json?v=' + Date.now(), { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (d) { apply(tab, on, d); })
      .catch(function () { apply(tab, on, null); });
  }

  root.MAVTodayPanel = { _test: { panelHtml: panelHtml, cardHtml: cardHtml, chipHtml: chipHtml, esc: esc, DEFAULT_NEW: DEFAULT_NEW } };
  if (typeof document !== 'undefined' && document.addEventListener) {
    // the injected rows (macro, sim) land asynchronously; wait so they are folded with the rest of the old overview
    var go = function () { setTimeout(init, 900); };
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', go); else go();
  }
})(typeof window !== 'undefined' ? window : globalThis);
