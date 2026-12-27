/* Infinity Music Downloader — mascot bus (契约 v1.1 §2 / §5；零依赖、无 canvas、无第三方库) */
(function () {
  'use strict';
  if (typeof window === 'undefined') return;

  var VERSION = '1.0';
  var CUES = ['idle', 'listening', 'thinking', 'searching', 'working', 'happy', 'surprised', 'error', 'shy'];
  var PRIO = { idle: 0, listening: 1, shy: 1, thinking: 2, searching: 3, working: 4, surprised: 5, happy: 6, error: 7 };
  var TTL = {
    idle: 0, listening: 1500, thinking: 8000, searching: 6000, working: 8000,
    happy: 2000, surprised: 1500, error: 3500, shy: 2500
  };
  var SOURCES = ['assistant', 'search', 'download', 'error', 'user', 'system'];
  var HISTORY_MAX = 20;

  /* ---- pure resolver (契约 §2.3) ---- */
  function resolveCue(prev, evt, baseline, now) {
    var base = CUES.indexOf(baseline) >= 0 ? baseline : 'idle';
    var t = Number.isFinite(now) ? now : Date.now();
    var ev = evt && typeof evt === 'object' ? evt : {};
    var cue = ev.cue;
    var valid = CUES.indexOf(cue) >= 0;
    var src = SOURCES.indexOf(ev.source) >= 0 ? ev.source : 'system';
    var prevState = prev && typeof prev === 'object' && CUES.indexOf(prev.cue) >= 0 ? prev : null;

    // 1) 判断当前状态是否仍有效（R3 到期回落基线）
    var cur = prevState;
    if (cur && cur.ttlMs > 0 && typeof cur.expiresAt === 'number' && t >= cur.expiresAt) {
      cur = null; // expired → treat as baseline
    }
    var basePrio = PRIO[base];

    if (!valid) {
      // 非法 cue：丢弃，不改状态（history 记录由总线负责）
      return { state: prevState, accepted: false };
    }
    var evPrio = PRIO[cue];
    // 当前状态：未过期用 prev；初始/已过期则视为基线态（ttl=0，持续有效）
    if (!cur) {
      cur = { cue: base, prio: basePrio, ttlMs: 0, expiresAt: null };
      var curActive = true;
    } else {
      curActive = (Number(cur.ttlMs) || 0) === 0 || t < (cur.expiresAt || 0);
    }
    var curPrio = PRIO[cur.cue] !== undefined ? PRIO[cur.cue] : basePrio;

    // R2：低优先级且当前未过期 → 不打断
    if (curActive && evPrio < curPrio) {
      return { state: prevState, accepted: false };
    }
    // R1：prio >= 当前 prio 立即生效；同值按新事件胜出
    var intensity = typeof ev.intensity === 'number' && isFinite(ev.intensity) ? Math.max(0, Math.min(1, ev.intensity)) : 0.6;
    var ttlMs;
    if (ev.ttlMs === 0) ttlMs = 0;
    else if (typeof ev.ttlMs === 'number' && isFinite(ev.ttlMs) && ev.ttlMs > 0) ttlMs = ev.ttlMs;
    else ttlMs = TTL[cue];
    var text = typeof ev.text === 'string' ? ev.text.slice(0, 40) : '';
    var state = {
      cue: cue,
      intensity: intensity,
      ttlMs: ttlMs,
      text: text,
      source: src,
      since: t,
      expiresAt: ttlMs === 0 ? null : t + ttlMs,
      seq: (prevState ? (Number(prevState.seq) || 0) : 0) + 1
    };
    return { state: state, accepted: true };
  }

  /* ---- state machine ---- */
  var state = null;
  var isBaselineState = true;
  var baseline = 'idle';
  var history = [];
  var droppedCount = 0;
  var listeners = [];
  var warned = {}; // one warn per kind
  var stageEl = null;
  var renderer = null;
  var lastRenderedSeq = 0;

  function warnOnce(key, msg) {
    if (warned[key]) return;
    warned[key] = true;
    try { if (typeof console !== 'undefined' && console.warn) console.warn('[IMDMascot] ' + msg); } catch (e) {}
  }

  function snapshotState() {
    if (!state) return null;
    return {
      cue: state.cue, intensity: state.intensity, ttlMs: state.ttlMs, text: state.text,
      source: state.source, since: state.since, expiresAt: state.expiresAt, seq: state.seq
    };
  }

  function baseState() {
    return {
      cue: baseline, intensity: 0.6, ttlMs: 0, text: '', source: 'system',
      since: Date.now(), expiresAt: null, seq: state ? state.seq : 0
    };
  }

  function recordHistory(cue, source, accepted, at) {
    history.push({ cue: String(cue), source: String(source), accepted: !!accepted, at: at });
    while (history.length > HISTORY_MAX) history.shift();
  }

  function notify() {
    var snap = snapshotState();
    for (var i = 0; i < listeners.length; i++) {
      try { listeners[i](snap); } catch (e) {}
    }
  }

  function applyToRenderer() {
    if (!renderer || typeof renderer.apply !== 'function') return;
    var st = snapshotState();
    if (!st) st = baseState();
    try { renderer.apply(st); } catch (e) { warnOnce('apply', 'renderer.apply failed: ' + (e && e.message)); }
    if (stageEl) {
      try {
        stageEl.setAttribute('data-mascot-cue', st.cue);
        if (renderer && renderer.id) stageEl.setAttribute('data-mascot-renderer', String(renderer.id));
      } catch (e) {}
    }
  }

  function expireCheck() {
    if (!state) return;
    if (state.ttlMs > 0 && typeof state.expiresAt === 'number' && Date.now() >= state.expiresAt) {
      var now = Date.now();
      var base = baseState();
      base.seq = (Number(state.seq) || 0) + 1;
      base.since = now;
      state = base;
      isBaselineState = true;
      applyToRenderer();
      notify();
    }
  }

  var expireTimer = null;
  function armExpire() {
    if (expireTimer) { try { clearTimeout(expireTimer); } catch (e) {} expireTimer = null; }
    if (!state || !(state.ttlMs > 0) || typeof state.expiresAt !== 'number') return;
    var wait = Math.max(0, state.expiresAt - Date.now());
    if (wait > 2147483000) return;
    try {
      expireTimer = setTimeout(function () {
        expireTimer = null;
        expireCheck();
      }, wait + 5);
    } catch (e) { expireTimer = null; }
  }

  function emit(evt) {
    var now = Date.now();
    var ev = evt && typeof evt === 'object' ? evt : {};
    var cue = ev.cue;
    var source = SOURCES.indexOf(ev.source) >= 0 ? ev.source : 'system';
    var valid = CUES.indexOf(cue) >= 0;
    if (!valid) {
      droppedCount += 1;
      recordHistory(String(cue), source, false, now);
      warnOnce('cue', 'dropped invalid cue: ' + String(cue));
      notify();
      return false;
    }
    var res = resolveCue(state, ev, baseline, now);
    if (!res.accepted) {
      recordHistory(cue, source, false, now);
      // 若当前状态已过期但被拒绝的 cue 优先级高不过基线，则仍应回落基线
      expireCheck();
      notify();
      return false;
    }
    state = res.state;
    isBaselineState = false;
    recordHistory(cue, source, true, now);
    armExpire();
    applyToRenderer();
    notify();
    return true;
  }

  function on(fn) {
    if (typeof fn !== 'function') return function () {};
    listeners.push(fn);
    return function off() {
      var i = listeners.indexOf(fn);
      if (i >= 0) listeners.splice(i, 1);
    };
  }

  function setBaseline(cue) {
    if (CUES.indexOf(cue) < 0) {
      warnOnce('baseline', 'ignored invalid baseline: ' + String(cue));
      return false;
    }
    baseline = cue;
    // 若当前处于基线态（初始 / TTL 到期回落 / 基线 ttl=0），立刻反映新基线
    var expired = state && state.ttlMs > 0 && typeof state.expiresAt === 'number' && Date.now() >= state.expiresAt;
    if (!state || isBaselineState || expired) {
      var st = baseState();
      st.seq = (Number(state && state.seq) || 0) + 1;
      st.since = Date.now();
      state = st;
      isBaselineState = true;
      armExpire();
      applyToRenderer();
      notify();
    }
    return true;
  }

  function getState() {
    expireCheck();
    return snapshotState();
  }

  function unmountRenderer() {
    if (!renderer) return;
    var old = renderer;
    renderer = null;
    try {
      if (typeof old.unmount === 'function') old.unmount();
    } catch (e) {
      warnOnce('unmount', 'renderer.unmount failed: ' + (e && e.message));
    }
    if (stageEl) {
      try { stageEl.removeAttribute('data-mascot-cue'); } catch (e) {}
    }
  }

  function makePlaceholder() {
    // 内置兜底渲染器（与 renderer_placeholder.js 同协议；若外部注册的占位渲染器不可用则用它）
    var builtin = window.__IMDMascotPlaceholderRenderer;
    if (builtin && typeof builtin.mount === 'function') return builtin;
    return {
      id: 'placeholder',
      mount: function (el) {
        var box = document.createElement('div');
        box.setAttribute('data-mascot-placeholder', '');
        box.textContent = '待机';
        el.appendChild(box);
      },
      apply: function (st) {
        var box = stageEl && stageEl.querySelector('[data-mascot-placeholder]');
        if (box) box.textContent = (st && st.cue) || 'idle';
      },
      unmount: function () {
        if (stageEl) { try { stageEl.textContent = ''; } catch (e) {} }
      }
    };
  }

  function fallbackToPlaceholder(reason) {
    warnOnce('fallback', 'renderer failed, falling back to placeholder: ' + reason);
    unmountRenderer();
    var ph = makePlaceholder();
    renderer = ph;
    try {
      if (stageEl && typeof ph.mount === 'function') ph.mount(stageEl);
    } catch (e) {}
    applyToRenderer();
  }

  function registerRenderer(r) {
    if (!r || typeof r !== 'object' || typeof r.mount !== 'function' || typeof r.apply !== 'function' || !r.id) {
      fallbackToPlaceholder('invalid renderer object');
      return false;
    }
    // 先 unmount 旧渲染器
    unmountRenderer();
    renderer = r;
    var el = stageEl;
    if (!el) {
      applyToRenderer();
      return true;
    }
    var fail = function (err) {
      fallbackToPlaceholder(String((err && err.message) || err || 'mount failed'));
    };
    try {
      var ret = r.mount(el);
      if (ret && typeof ret.then === 'function') {
        ret.then(function () { applyToRenderer(); }, fail);
      } else {
        applyToRenderer();
      }
    } catch (e) {
      fail(e);
      return false;
    }
    return true;
  }

  function mouth(level) {
    if (!renderer || typeof renderer.setMouth !== 'function') return;
    try { renderer.setMouth(Math.max(0, Math.min(1, Number(level) || 0))); } catch (e) {}
  }

  function setStage(el) {
    stageEl = el || null;
    if (!stageEl) return;
    if (!state) {
      state = baseState();
      isBaselineState = true;
    }
    if (!renderer) {
      var ph = makePlaceholder();
      renderer = ph;
      try { ph.mount(stageEl); } catch (e) {}
    } else {
      try { if (typeof renderer.mount === 'function') renderer.mount(stageEl); } catch (e) {}
    }
    applyToRenderer();
  }

  /* ---- diagnostics snapshot (read-only) ---- */
  function diagSnapshot() {
    expireCheck();
    var h = [];
    for (var i = 0; i < history.length; i++) h.push({ cue: history[i].cue, source: history[i].source, accepted: history[i].accepted, at: history[i].at });
    return {
      version: VERSION,
      renderer: renderer ? String(renderer.id) : null,
      state: snapshotState(),
      baseline: baseline,
      history: h,
      droppedCount: droppedCount
    };
  }

  window.IMDMascot = {
    version: VERSION,
    bus: { emit: emit, on: on },
    setBaseline: setBaseline,
    getState: getState,
    registerRenderer: registerRenderer,
    mouth: mouth,
    // 内部扩展（非契约必需）：供页面挂载 stage 槽与诊断
    _setStage: setStage,
    _resolveCue: resolveCue,
    _cues: CUES.slice()
  };
  Object.defineProperty(window, '__imdMascot', { enumerable: true, get: diagSnapshot });
})();
