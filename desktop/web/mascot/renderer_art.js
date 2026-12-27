/* Infinity Music Downloader — 看板娘定稿美术渲染器（契约 v1.3 §13）
 * id: 'art'；只读 State，仅操作 [data-role="mascot-stage"] 槽内节点。
 * 定稿立绘 ui-v2/assets/mascot_stage.png + 4 态徽章；图片加载失败自动回落 placeholder。
 * 无网络请求、无绘图上下文、无 RAF、无定时器、无第三方库。 */
(function () {
  'use strict';
  if (typeof window === 'undefined' || !window.IMDMascot || typeof window.IMDMascot.registerRenderer !== 'function') return;

  var ART_SRC = 'ui-v2/assets/mascot_stage.png';
  var BADGE = {
    idle: 'ui-v2/assets/badge/badge_idle_face_108.png',
    busy: 'ui-v2/assets/badge/badge_downloading_face_108.png',
    done: 'ui-v2/assets/badge/badge_done_face_108.png',
    fail: 'ui-v2/assets/badge/badge_fail_face_108.png'
  };
  var WORDS = {
    idle: '待机', listening: '在听', thinking: '思考中', searching: '搜索中',
    working: '处理中', happy: '完成', surprised: '咦？', error: '出错', shy: '害羞'
  };
  function badgeFor(cue) {
    if (cue === 'happy') return 'done';
    if (cue === 'error') return 'fail';
    if (cue === 'thinking' || cue === 'searching' || cue === 'working') return 'busy';
    return 'idle';
  }

  var stage = null;
  var artEl = null;
  var badgeEl = null;
  var labelEl = null;
  var failed = false;

  function clearStage() {
    if (stage) {
      try { while (stage.firstChild) stage.removeChild(stage.firstChild); } catch (e) {}
    }
    artEl = null; badgeEl = null; labelEl = null;
  }

  function fallbackToPlaceholder() {
    if (failed) return;
    failed = true;
    var ph = window.__IMDMascotPlaceholderRenderer;
    if (ph && window.IMDMascot && typeof window.IMDMascot.registerRenderer === 'function') {
      try { window.IMDMascot.registerRenderer(ph); } catch (e) {}
    }
  }

  function applyCue(cue) {
    if (stage) {
      try { stage.setAttribute('data-mascot-cue', String(cue || 'idle')); } catch (e) {}
    }
    if (badgeEl) {
      var src = BADGE[badgeFor(cue)];
      if (badgeEl.getAttribute('src') !== src) badgeEl.setAttribute('src', src);
    }
    if (labelEl) labelEl.textContent = WORDS[cue] || '';
  }

  var renderer = {
    id: 'art',
    mount: function (el) {
      if (!el) return;
      failed = false;
      clearStage();
      stage = el;
      try {
        el.setAttribute('data-mascot-renderer', 'art');
        el.classList.add('mascot-art-stage');
      } catch (e) {}
      var img = document.createElement('img');
      img.className = 'mascot-art-img';
      img.alt = '';
      img.draggable = false;
      img.setAttribute('aria-hidden', 'true');
      img.addEventListener('error', function () { fallbackToPlaceholder(); });
      img.src = ART_SRC;
      el.appendChild(img);
      artEl = img;

      var badge = document.createElement('img');
      badge.className = 'mascot-art-badge';
      badge.alt = '';
      badge.draggable = false;
      badge.setAttribute('aria-hidden', 'true');
      badge.src = BADGE.idle;
      el.appendChild(badge);
      badgeEl = badge;

      var label = document.createElement('span');
      label.className = 'mascot-art-label';
      label.setAttribute('aria-hidden', 'true');
      el.appendChild(label);
      labelEl = label;
    },
    apply: function (state) {
      var cue = (state && state.cue) || 'idle';
      if (stage) {
        try { stage.setAttribute('data-mascot-renderer', 'art'); } catch (e) {}
      }
      applyCue(cue);
    },
    unmount: function () {
      clearStage();
      stage = null;
    }
  };

  window.IMDMascot.registerRenderer(renderer);
})();
