/* Infinity Music Downloader — 看板娘占位渲染器（契约 v1.1 §5 / §9；纯 DOM/CSS，无 canvas、无 RAF、无定时器、无第三方库） */
(function () {
  'use strict';
  if (typeof window === 'undefined') return;

  var WORDS = {
    idle: '待机', listening: '在听', thinking: '思考中', searching: '搜索中',
    working: '处理中', happy: '完成', surprised: '咦？', error: '出错', shy: '害羞'
  };
  var COLORS = {
    idle: '#9aa4b5', listening: '#7d9cff', thinking: '#ffd166', searching: '#ffb02e',
    working: '#ff7a00', happy: '#3ddc97', surprised: '#c084fc', error: '#ff6b6b', shy: '#ff8fb3'
  };

  var rootEl = null;
  var boxEl = null;
  var dotEl = null;
  var wordEl = null;

  function clear() {
    if (rootEl) {
      try { while (rootEl.firstChild) rootEl.removeChild(rootEl.firstChild); } catch (e) {}
    }
    boxEl = null; dotEl = null; wordEl = null;
  }

  var renderer = {
    id: 'placeholder',
    mount: function (stageEl) {
      if (!stageEl) return;
      rootEl = stageEl;
      clear();
      var box = document.createElement('div');
      box.setAttribute('data-mascot-placeholder', '');
      box.style.cssText = 'width:100%;height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;'
        + 'border-radius:14px;border:1px dashed rgba(255,255,255,.15);background:rgba(255,255,255,.03);'
        + 'color:#9aa4b5;font-size:12px;user-select:none;box-sizing:border-box;padding:8px;text-align:center;';
      var dot = document.createElement('span');
      dot.setAttribute('data-mascot-dot', '');
      dot.style.cssText = 'width:18px;height:18px;border-radius:50%;background:#9aa4b5;display:block;flex:none;';
      var word = document.createElement('span');
      word.setAttribute('data-mascot-word', '');
      word.style.cssText = 'line-height:1.2;letter-spacing:.5px;';
      word.textContent = '待机';
      box.appendChild(dot);
      box.appendChild(word);
      stageEl.appendChild(box);
      boxEl = box; dotEl = dot; wordEl = word;
      stageEl.setAttribute('data-mascot-renderer', 'placeholder');
    },
    apply: function (state) {
      var cue = state && WORDS[state.cue] ? state.cue : 'idle';
      if (rootEl) rootEl.setAttribute('data-mascot-cue', cue);
      if (dotEl) dotEl.style.background = COLORS[cue] || COLORS.idle;
      if (wordEl) wordEl.textContent = WORDS[cue] || WORDS.idle;
    },
    unmount: function () {
      clear();
      rootEl = null;
    }
  };

  // 供 mascot_bus.js 在 mount 失败时复用（不参与任何第三方依赖）
  window.__IMDMascotPlaceholderRenderer = renderer;

  if (window.IMDMascot && typeof window.IMDMascot.registerRenderer === 'function') {
    try { window.IMDMascot.registerRenderer(renderer); } catch (e) {}
  }
})();
